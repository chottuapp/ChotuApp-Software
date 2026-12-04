"""Owner-selected public HTML grocery pages; exact source offers and breadcrumbs."""
import hashlib,html,json,os,re,time
import requests
from pathlib import Path
from decimal import Decimal,InvalidOperation
from urllib.parse import urlsplit,urljoin,parse_qsl,urlencode,urlunsplit
from bs4 import BeautifulSoup
BASE='https://www.naheed.pk';STORE='ChotuApp Groceries'
class IncompleteProduct(ValueError):pass
class ProductReviewRequired(ValueError):pass
class GroceryScopeRedirect(ValueError):
 def __init__(self,requested,actual,html):
  super().__init__('Unverified grocery response or scope-changing redirect')
  self.requested=requested;self.actual=actual;self.html=html

def norm(value):return re.sub(r'\s+',' ',html.unescape(str(value or ''))).strip()
def source_brand_name(value):
 brand=norm(value)
 if brand.casefold() in ('','unbranded','no brand','n/a','unknown','generic','-'):return ''
 return brand

def amount(value):
 try:v=Decimal(str(value))
 except InvalidOperation:raise ProductReviewRequired('Invalid source price')
 if not v.is_finite() or v<=0 or v*10000!=(v*10000).to_integral_value():raise ProductReviewRequired('Unsupported exact PKR price')
 return v

def electronic_item(name,categories):
 taxonomy=' > '.join(categories)
 if re.search(r'\b(?:electronics?|mobile phones?|smartphones?|computers?|computer accessories|home appliances?|kitchen appliances?|audio equipment|headphones?|cameras?)\b',taxonomy,re.I):return True
 objects=r'\b(?:laptops?|smartphones?|smartwatches?|earbuds?|headphones?|headsets?|power banks?|chargers?|usb cables?|hair dryers?|hair straighteners?|electric shavers?|electric toothbrush(?:es)?|digital thermometers?|baby monitors?|blood pressure monitors?|vibrators?)\b'
 if re.search(objects,name+' '+taxonomy,re.I):return True
 return bool(re.search(r'\b(?:electric|rechargeable|battery[ -]operated)\b.{0,35}\b(?:kettle|iron|fan|heater|blender|mixer|trimmer|massager|toy|toothbrush)\b',name,re.I))

def category_listing_exclusion(category,name,breadcrumb):
 if category!='Chicken/Frozens':return None
 if re.search(r'\b(?:beef|mutton|veal)\b',name+' '+breadcrumb.rsplit(' > ',1)[-1],re.I):
  return 'Owner category rule: beef, mutton or veal excluded'
 return None

# Match sold objects from the exact product title and its verified source leaf.
CATEGORY_PRODUCTS={
 'Atta, Rice & Oil':r'atta|wheat flour|maida|all purpose flour|besan|gram flour|suji|soo[jj]i|semolina|rice|cooking oil|banaspati|vanaspati|olive oil|mustard oil|canola oil|sunflower oil|vegetable oil|soybean oil|corn oil',
 'Dairy Eggs':r'milk|yog[hu]?urt|dahi|butter|desi ghee|cheese|cream|eggs?',
 'Snacks':r'chips|crisps|nimc?ko|nimco|pop\s*corn|biscuits?|cookies|cookie|wafers?|chocolates?|cand(?:y|ies)|chewing gum|bubble gum|cupcakes?|cakes?|crackers?|nachos',
 'Fruits':r'apples?|bananas?|oranges?|kinnows?|mango(?:es|s)?|grapes?|pomegranates?|guavas?|papayas?|watermelons?|melons?|strawberr(?:y|ies)|pineapples?|peaches|peach|pears?|lemons?',
 'Vegetables':r'potato(?:es)?|onions?|tomato(?:es)?|garlic|ginger|green chill(?:i|ies)|capsicum|cucumbers?|carrots?|cabbage|cauliflower|spinach|lady[ -]?fingers?|okra|peas|brinjal|eggplants?|aubergines?|lemons?|coriander|mint|spring onions?',
 'Chicken/Frozens':r'chicken|nuggets?|fries|samosas?|parathas?|(?:seekh|shami) kababs?|kebabs?|kababs?|spring rolls?|fish|pizza',
 'Beverages':r'soft drinks?|mineral water|drinking water|juices?|energy drinks?|(?:flavou?red|chocolate|strawberry|banana|mango) milk|milk drinks?|squash|syrups?|iced tea|coconut water|sports drinks?|soda|cola',
 'Cleaning':r'washing powder|laundry detergent|(?:liquid )?detergent|dishwash(?:ing|er)?|dish wash|toilet cleaner|floor cleaner|glass cleaner|bleach|phenyl|bathroom cleaner|toilet freshener|air freshener|scrubbers?|garbage bags?|trash bags?|tissue rolls?|toilet rolls?',
 'Personal Care':r'shampoos?|conditioners?|hair oils?|hair gels?|soaps?|body wash|face wash|facial wash|toothpastes?|toothbrush(?:es)?|mouthwash(?:es)?|deodorants?|perfumes?|body lotions?|moisturi[sz]ers?|shaving creams?|razors?|sanitary pads?|hand wash',
 'Tea & Coffee':r'black tea|green tea|tea bags?|tea whiteners?|coffee|cappuccino|hot chocolate|herbal tea|tea',
 'Baby Products':r'diapers?|baby wipes|baby (?:lotions?|shampoos?|soaps?|powder|oils?|creams?|food|cereals?|formula)|infant formula|feeding bottles?|baby bottles?|nipples|teats|bibs|burp cloths|breastfeeding|bottle warmers?|sterili[sz]ers?',
}
EXACT_TYPE_LEAVES={
 'Dairy Eggs':{'Eggs','Yoghurt','Cheese & Cream'},
 'Snacks':{'Biscuits','Wafers','Chocolates','Chips & Crisps','Popcorn','Candies & Jellies','Bubble Gum','Cakes'},
 'Beverages':{'Soft Drinks & Soda','Drinking Water','Juices','Energy Drinks','Squash & Syrup Flavors'},
 'Cleaning':{'Air Fresheners','Trash Bags','Tissue & Toilet Rolls'},
 'Personal Care':{'Face Wash','Toothpaste','Mouthwashes','Men Deodorants','Women Deodorants','Men Perfumes','Women Perfumes'},
 'Baby Products':{'Diapers','Baby Wipes','Baby Formula','Cereal & Baby Food','Bottles & Accessories','Breastfeeding','Nipples','Bibs & Burp Cloths'},
}
def requested_category_type(group,name,taxonomy):
 leaf=taxonomy.rsplit(' > ',1)[-1]
 name=norm(name)
 if group in ('Fruits','Vegetables') and re.search(r'\b(?:juice|jam|nectar|syrup|juice drink|powder|canned|pickle|dried|frozen|puree|flavou?r)\b',name,re.I):return False
 if group=='Dairy Eggs' and re.search(r'\b(?:(?:flavou?red|chocolate|strawberry|banana|mango) milk|non[- ]dairy|oat milk|soy milk|almond milk|whiteners?|cream[- ]of)\b',name,re.I):return False
 if group=='Tea & Coffee' and re.search(r'\b(?:iced tea|tea tree|tea cups?|tea sets?|tea makers?|coffee makers?)\b',name,re.I):return False
 if group=='Personal Care' and re.search(r'\b(?:baby|infant)\b',name,re.I):return False
 if group=='Chicken/Frozens' and category_listing_exclusion(group,name,taxonomy):return False
 return leaf in EXACT_TYPE_LEAVES.get(group,()) or bool(re.search(r'\b(?:'+CATEGORY_PRODUCTS[group]+r')\b',name,re.I))

def matches_category_listing(scope,group,name,taxonomy):
 if category_listing_exclusion(group,name,taxonomy):return False
 # Actual category navigation is evidence when the product breadcrumb confirms
 # membership. Mixed brand/search and cross-category listings still need the
 # exact product-type rules.
 path=urlsplit(scope['url']).path
 if group==scope['group'] and not scope.get('also_groups') and '/' in path.strip('/'):
  ancestors={norm(part).casefold() for part in taxonomy.split(' > ')}
  if norm(scope['label']).casefold() in ancestors:return True
 return requested_category_type(group,name,taxonomy)

def select_requested_listing(scopes,product):
 taxonomy=' > '.join(c['name'] for c in product['categories'])
 by_group={}
 for scope in scopes:
  for group in (scope['group'],*scope.get('also_groups',())):
   if matches_category_listing(scope,group,product['name'],taxonomy):by_group.setdefault(group,scope)
 if len(by_group)!=1:raise IncompleteProduct('Requested product type absent or conflicting across Naheed listings; source retained for review')
 group,scope=next(iter(by_group.items()))
 return scope['url'],group

def listing_total(text):
 match=re.search(r'\bof\s+([\d,]+)\b',text,re.I) or re.search(r'\b([\d,]+)\s+items?\b',text,re.I)
 if not match:raise ValueError('Unknown source listing total format; no guessed completion')
 return int(match[1].replace(',',''))

def product(page,url):
 soup=BeautifulSoup(page,'html.parser');canonical=soup.select_one('link[rel=canonical][href]');title=soup.select_one('h1 [itemprop=name],h1 .base,h1')
 if not canonical or urljoin(url,canonical['href']).rstrip('/')!=url.rstrip('/') or not title:raise ProductReviewRequired('Exact product canonical/name unverified')
 name=norm(title.get_text(' ',strip=True))
 source_categories=[norm(a.get_text(' ',strip=True)) for a in soup.select('.breadcrumbs li a[href]')]
 if electronic_item(name,source_categories):raise IncompleteProduct('Owner grocery rule: electronic item excluded; original product retained in skip receipt')
 box=soup.select_one('.product-info-main [data-product-id][data-role=priceBox]')
 if not box or not str(box.get('data-product-id','')).isdigit():raise IncompleteProduct('Source product ID absent')
 if soup.select_one('.super-attribute-select,.swatch-attribute,.product-options-wrapper select,.product-options-wrapper input[type=radio]'):raise IncompleteProduct('Selectable source options require exact per-variant offers; no option/price guessed')
 ident=int(box['data-product-id']);sku=soup.select_one('.product-info-main .sku,.product.attribute.sku .value');brand=soup.select_one('.product-info-main .brand-name a')
 brand=norm(brand.get_text(' ',strip=True)) if brand else ''
 if re.search(r'\bnaheed\b',name+' '+brand,re.I):raise IncompleteProduct('Retailer-branded product excluded; original brand is not renamed')
 structured=[]
 def walk(v):
  if isinstance(v,dict):
   if v.get('@type')=='Product' and v not in structured:structured.append(v)
   for item in v.values():walk(item)
  elif isinstance(v,list):
   for item in v:walk(item)
 for script in soup.select('script[type="application/ld+json"]'):
  try:walk(json.loads(script.get_text()))
  except (ValueError,TypeError):continue
 candidates=[p for p in structured if norm(p.get('name'))==name]
 if len(candidates)>1:raise ProductReviewRequired('Conflicting repeated source product identity/schema; no offer guessed')
 if not candidates:raise IncompleteProduct('Matching source product schema missing')
 raw=candidates[0];offers=raw.get('offers');offers=offers if isinstance(offers,list) else [offers]
 if len(offers)!=1 or not isinstance(offers[0],dict) or offers[0].get('priceCurrency')!='PKR':raise IncompleteProduct('Exact single PKR source offer missing')
 offer=offers[0];price=amount(offer.get('price'));final=box.select_one('[data-price-type=finalPrice][data-price-amount]');old=box.select_one('[data-price-type=oldPrice][data-price-amount]')
 if not final or amount(final['data-price-amount'])!=price:raise ProductReviewRequired('Visible/schema source price conflict')
 regular=amount(old['data-price-amount']) if old else price
 if regular<price:raise ProductReviewRequired('Source regular/selling prices disagree')
 availability=str(offer.get('availability') or '').rsplit('/',1)[-1]
 if availability not in ('InStock','OutOfStock','SoldOut'):raise IncompleteProduct('Source stock unknown')
 available=availability=='InStock'
 stock=soup.select_one('.att-stock .attribute-value,.stock.available,.stock.unavailable')
 if stock:
  label=norm(stock.get_text(' ',strip=True)).lower()
  if label in ('in stock','out of stock') and (label=='in stock')!=available:raise ProductReviewRequired('Visible/schema source stock conflict')
 links=soup.select('.breadcrumbs li a[href]');categories=[dict(name=norm(a.get_text(' ',strip=True)),link=urljoin(url,a['href'])) for a in links if norm(a.get_text(' ',strip=True)).lower()!='home']
 categories=[c for c in categories if urlsplit(c['link']).hostname==urlsplit(BASE).hostname]
 if not categories:raise IncompleteProduct('Source product breadcrumb category missing')
 body=[]
 for node in soup.select('.product.attribute.description .value,.product.attribute.overview .value,#description .value,[itemprop=description],.product-description'):
  if node.find_parent(class_=re.compile(r'product-item|related|upsell|crosssell')):continue
  text=node.get_text('\n',strip=True)
  if text and text not in body:body.append(text)
 if isinstance(raw.get('description'),str):
  text=BeautifulSoup(raw['description'],'html.parser').get_text('\n',strip=True)
  if text and text not in body:body.append(text)
 specs=[]
 for row in soup.select('#product-attribute-specs-table tr'):
  cells=row.select('th,td')
  if len(cells)==2:specs.append(norm(cells[0].get_text())+': '+norm(cells[1].get_text()))
 description='\n\n'.join(body+specs)
 if re.search(r'(?i)(?:manufactured|produced|packed)\s+by\s+naheed',description):raise IncompleteProduct('Retailer manufacturer identity cannot be relabelled')
 description=re.sub(r'(?i)\bnaheed(?:\.pk)?(?:\s+(?:supermarket|superstore))?\b',STORE,description)
 images=[]
 for a in soup.select('.MagicZoom[href],a[data-zoom-id][href]'):
  value=a.get('href','')
  if value.startswith('https://') and value not in [i['src'] for i in images]:images.append(dict(src=value))
 if not images:
  for im in soup.select('.product.media img[itemprop=image],.gallery-placeholder__image'):
   value=im.get('src','')
   if value.startswith('https://'):images.append(dict(src=value))
 schema_images=raw.get('image') or []
 for value in schema_images if isinstance(schema_images,list) else [schema_images]:
  value=value.get('url') if isinstance(value,dict) else value
  if isinstance(value,str) and value.startswith('https://') and value not in [im['src'] for im in images]:images.append(dict(src=value))
 p=dict(id=ident,name=name,title=name,sku=norm(sku.get_text()) if sku else str(raw.get('sku') or ''),permalink=url,_source_url=url,body_html=description,description=description,short_description='',type='simple',is_in_stock=available,is_purchasable=available,is_on_backorder=False,prices=dict(currency_code='PKR',currency_minor_unit=4,regular_price=str(int(regular*10000)),price=str(int(price*10000)),sale_price=str(int(price*10000))),images=images,categories=categories,manufacturer=brand,source_response_sha256=hashlib.sha256(page.encode()).hexdigest())
 return p

def scope_supported(group,p):
 context=' '.join(c['name'] for c in p['categories'])+' '+p['name']
 nonfood={'Beauty & Personal Care','Shampoo & Hair Care','Soap & Body Wash','Condoms Wellness'}
 if group not in nonfood and re.search(r'\b(?:cosmetics?|skincare|skin care|hair care|shampoos?|toiletries|fragrances?)\b',context,re.I):return False
 if group=='Milk & Dairy':return bool(re.search(r'\b(?:milk|dairy|cheese|yog[hu]?urt|butter|cream)\b',context,re.I))
 if group=='Shampoo & Hair Care':return bool(re.search(r'\b(?:hair|shampoo|conditioner|scalp)\b',context,re.I))
 if group=='Pet Food':return bool(re.search(r'\b(?:pet food|cat food|dog food|treats?|kibble)\b',context,re.I))
 if group=='Condoms Wellness':return bool(re.search(r'\b(?:condoms?|lubricants?|sexual|intimate|contracept)\b',context,re.I))
 return True

def order_grocery_products(products,headings):
 positions={name:index for index,name in enumerate(headings)}
 def sort_key(product):
  brand=source_brand_name(product.get('manufacturer'))
  return positions[product['owner_category']],not brand,brand.casefold()
 return sorted(products,key=sort_key)

def live_grocery_source_path():
 if not os.environ.get('CLOUD_RUNNER_GROUP','').endswith('-naheed-categories'):return None
 data=os.environ.get('CHOTUAPP_CLOUD_DATA')
 return Path(data)/'grocery-live-source.json' if data else None

class PublicCatalog:
 label='Owner-selected public HTML'
 def __init__(self,g,log,brand_refresh=False,category_listings=False):
  self.brand_proofs=[]
  self.g=g;self.log=log;self.products={};self.last=0;self.force_fresh=False;self.coverage_issues=[];self.coverage_status='incomplete';self.scope_count_changed=False;self.scope_totals=[]
  local=Path(__file__).with_name('chotu-groceries-request.json');local=local if local.exists() else Path(__file__).parent/'cloud/chotu-groceries-request.json'
  self.request=json.loads(local.read_text())
  self.category_listings=category_listings
  if category_listings:
   config=local.with_name('chotu-groceries-categories.json')
   self.request=json.loads(config.read_text())
  elif brand_refresh:
   from naheed_brand_support import load_request
   request=load_request()
   if request:self.request=dict(pages=request['brands'])
 def supports(self,base):return base.rstrip('/')==BASE
 def read_page(self,url):
  p=urlsplit(url)
  if p.scheme!='https' or p.hostname!=urlsplit(BASE).hostname or p.username or p.password:raise ValueError('Outside exact grocery source host')
  self.g['_chotu_wait']()
  cache=getattr(self.g.get('_chotu_tls'),'saved_response_cache',None)
  cached=cache.get(url) if cache and not self.force_fresh else None
  if cached is None:
   delay=max(0,self.last+1.5-time.monotonic())
   if delay:self.g['_chotu_backoff'](delay,'Selected public grocery page pacing')
   self.last=time.monotonic()
  self.g.get('_chotu_debug_stage',lambda *a:None)('Grocery listing pages' if p.path.startswith(('/catalogsearch/','/allproducts')) else 'Grocery source product pages')
  self.g.get('_chotu_debug_request',lambda *a:None)(url,1)
  getter=(getattr(self.g['S'],'get_fresh',None) or self.g['S'].get) if self.force_fresh else self.g['S'].get
  for attempt in range(3):
   try:
    r=cached if cached is not None else getter(url,timeout=(15,45));break
   except (requests.exceptions.Timeout,requests.exceptions.ConnectionError) as exc:
    if isinstance(exc,requests.exceptions.SSLError):raise
    if attempt==2:raise RuntimeError('SOURCE PAUSED: grocery public request timed out after 3 attempts; retry saved store after at least 300s; checkpoint retained') from exc
    self.log('GROCERY REQUEST RETRY: transient connection/timeout; attempt '+str(attempt+2)+'/3')
    self.g['_chotu_wait']();self.g['_chotu_backoff']((5,15)[attempt],'Grocery transient request retry')
  self.g.get('_chotu_debug_response',lambda *a,**k:None)(r.status_code,len(r.content),cached=bool(getattr(r,'_chotu_cache_hit',False)))
  if r.status_code in (429,500,502,503,504):raise RuntimeError('SOURCE PAUSED: grocery public source temporary failure; retry saved store after at least 300s. Checkpoint retained')
  if r.status_code in (401,403):raise RuntimeError('SOURCE BLOCKED: grocery public page denied; no login, alternate API or challenge bypass attempted')
  r.raise_for_status()
  if len(r.content)>8*1024*1024:raise ValueError('Grocery response exceeds verified size bound')
  if re.search(r'cf-chl-|<title>\s*(?:Just a moment|Attention Required)',r.text,re.I):raise RuntimeError('SOURCE BLOCKED: source challenge; original requests retained')
  actual=urlsplit(r.url)
  self.last_response_identity=dict(requested=urlunsplit((p.scheme,p.hostname,p.path,urlencode([(k,v) for k,v in parse_qsl(p.query) if k in ('q','manufacturer','p')]),'')),actual=urlunsplit((actual.scheme,actual.hostname or '',actual.path,urlencode([(k,v) for k,v in parse_qsl(actual.query) if k in ('q','manufacturer','p')]),'')))
  if actual.scheme!=p.scheme or actual.netloc!=p.netloc or actual.path.rstrip('/')!=p.path.rstrip('/') or any(dict(parse_qsl(actual.query)).get(k)!=v for k,v in parse_qsl(p.query) if k in ('q','manufacturer','p')):
   if cached is not None:
    self.force_fresh=True
    try:return self.read_page(url)
    finally:self.force_fresh=False
   raise GroceryScopeRedirect(url,r.url,r.text)
  return r.text
 def discover_scope(self,scope):
  if scope.get('brand') and not scope.get('_resolved_brand'):
   from naheed_brand_support import discover_brand_scope
   return discover_brand_scope(self,scope)
  self.scope_count_changed=False;self.scope_totals=[]
  queue=[scope['url']];seen=set();discovered=set();expected=None
  self.scope_partial=(discovered,seen);self.scope_expected=None;self.scope_total_text=None
  seed=urlsplit(scope['url']);seed_query=dict(parse_qsl(seed.query))
  while queue:
   url=queue.pop(0)
   if url in seen:raise ValueError('Grocery pagination loop; scope incomplete')
   if len(seen)>=1000:raise ValueError('Grocery scope page bound exceeded')
   seen.add(url);soup=BeautifulSoup(self.read_page(url),'html.parser')
   selector='#product_result a[href], .products-grid .product-item a.product-item-link[href], .products.list.items .product-item a.product-item-link[href], .ais-Hits-item a[href]'
   nodes=soup.select(selector)
   if self.force_fresh or soup.select_one('#load-more') or not nodes and soup.select_one('#product_result,.search-result-page'):
    cache=getattr(self.g.get('_chotu_tls'),'saved_response_cache',None);cache_key=url+('#chotu-rendered-candidates-v1' if scope.get('_candidate_only') else '#chotu-rendered-listing-v2')
    saved=cache.get(cache_key) if cache and not self.force_fresh else None
    if saved is None:
     from grocery_browser_support import render_listing,ListingRenderIncomplete
     options={'brand':scope['brand']} if scope.get('brand') and seed.path.startswith('/catalogsearch/') else {}
     if scope.get('_candidate_only'):options['load_all']=False
     try:rendered=render_listing(url,self.g['_chotu_wait'],self.log,**options)
     except ListingRenderIncomplete:
      # Retain source-visible first-batch cards even when later UI loading fails.
      for a in nodes:
       item=urljoin(url,a['href']);part=urlsplit(item)
       if part.hostname==seed.hostname and part.scheme=='https' and not part.query and not part.fragment and part.path.strip('/') and not part.path.strip('/').count('/') and part.path.rstrip('/') not in ('/allproducts','/customer','/checkout','/wishlist','/cart'):discovered.add(item)
      count=soup.select_one('.toolbar-amount')
      if count:
       self.scope_total_text=count.get_text(' ',strip=True)
       try:self.scope_expected=listing_total(self.scope_total_text)
       except ValueError:pass # Preserve original rendering exception and unresolved source text.
      raise
     if cache:
      import requests
      saved=requests.Response();saved.status_code=200;saved.url=url;saved._content=rendered.encode();saved.encoding='utf-8';saved.headers['Content-Type']='text/html';cache.put(cache_key,saved)
    else:rendered=saved.text
    soup=BeautifulSoup(rendered,'html.parser');nodes=soup.select(selector)
   main=soup.select_one('main')
   if scope.get('brand') and seed.path.rstrip('/')=='/allproducts' and seed_query.get('manufacturer') and main:
    from naheed_brand_support import brand_key
    heading=main.select_one('h1') or soup.select_one('h1')
    verified=heading and brand_key(heading.get_text(' ',strip=True))==brand_key(scope['brand']+' - All Products')
    if verified and not nodes and 'There are currently no products available' in main.get_text(' ',strip=True):
     return set(),0,seen
   if not nodes and not re.search(r"We can.t find products|No products found|No products for query|Your search returned no results",soup.get_text(' ',strip=True),re.I):
    from grocery_browser_support import ListingRenderIncomplete
    raise ListingRenderIncomplete('Public grocery listing schema unverified; affected scope requires review')
   for a in nodes:
    item=urljoin(url,a['href']);parsed=urlsplit(item)
    if parsed.hostname!=seed.hostname or parsed.scheme!='https':
     if 'product-item-link' in (a.get('class') or []):raise ValueError('Foreign product source URL')
     continue
    # Public result cards also contain wishlist/cart actions and fragment links.
    if parsed.query or parsed.fragment or parsed.path.strip('/').count('/') or parsed.path.rstrip('/') in ('','/allproducts','/customer','/checkout','/wishlist','/cart'):continue
    discovered.add(item)
   if scope.get('_candidate_only'):return discovered,None,seen
   count=soup.select_one('.toolbar-amount')
   if scope.get('brand') and soup.html and soup.html.get('data-chotu-selected-brand'):
    from naheed_brand_support import brand_key
    if brand_key(soup.html['data-chotu-selected-brand'])!=brand_key(scope['brand']) or not str(soup.html.get('data-chotu-brand-total','')).isdigit():raise ValueError('Selected public brand count identity mismatch')
    selected_total=int(soup.html['data-chotu-brand-total'])
    if expected is not None and expected!=selected_total:self.scope_count_changed=True
    expected=selected_total;self.scope_expected=selected_total
    if selected_total not in self.scope_totals:self.scope_totals.append(selected_total)
   if count:
    self.scope_total_text=count.get_text(' ',strip=True)
    try:total=listing_total(self.scope_total_text)
    except ValueError as exc:
     from grocery_browser_support import ListingRenderIncomplete
     raise ListingRenderIncomplete('Public grocery listing total unresolved; source toolbar: '+self.scope_total_text[:500]) from exc
    if total is not None:
     if expected is not None and expected!=total:self.scope_count_changed=True
     if total not in self.scope_totals:self.scope_totals.append(total)
     expected=total;self.scope_expected=total
   candidates=[]
   for a in soup.select('.pages a[href],a.next[href]'):
    item=urljoin(url,a['href']);part=urlsplit(item);query=dict(parse_qsl(part.query))
    if part.hostname!=seed.hostname or part.path.rstrip('/')!=seed.path.rstrip('/') or {k:v for k,v in query.items() if k!='p'}!=seed_query:continue
    if item not in seen and item not in queue and item not in candidates:candidates.append(item)
   queue.extend(candidates)
  return discovered,expected,seen

 def catalog(self):
  urls={};coverage=[];self.coverage_issues=[];next_preview=0
  for index,scope in enumerate(self.request['pages'],1):
   from grocery_browser_support import ListingRenderIncomplete
   cache=getattr(self.g.get('_chotu_tls'),'saved_response_cache',None)
   snapshot_key=scope['url']+'#chotu-scope-snapshot-v1'
   saved=cache.get(snapshot_key) if cache else None
   render_error=None;response_identity=None
   if saved is not None:
    snapshot=saved.json()
    if snapshot.get('scope_url')!=scope['url'] or snapshot.get('version')!=1:raise ValueError('Grocery checkpoint scope identity mismatch')
    discovered=set(snapshot['links']);seen=set(snapshot['pages']);expected=snapshot['total']
    if any(urlsplit(u).hostname!='www.naheed.pk' or urlsplit(u).scheme!='https' for u in discovered|seen):raise ValueError('Foreign grocery checkpoint URL')
    self.scope_count_changed=snapshot['count_changed'];self.scope_totals=snapshot['totals']
    self.log('GROCERY SCOPE CACHE: retained traversed scope '+str(index)+'/'+str(len(self.request['pages'])))
   else:
    discovered=set();seen=set();expected=None
    self.scope_partial=(set(),set());self.scope_expected=None;self.scope_total_text=None
    self.scope_count_changed=False;self.scope_totals=[];self.last_response_identity=None
    try:
     discovered,expected,seen=self.discover_scope(scope)
     if self.scope_count_changed or expected is not None and len(discovered)!=expected:
      self.log('GROCERY RECHECK: '+scope['url']+'; source total '+str(expected)+'; '+str(len(discovered))+' visible links; rechecking fresh public UI and all linked pages')
      self.force_fresh=True
      try:discovered,expected,seen=self.discover_scope(scope)
      finally:self.force_fresh=False
    except (ListingRenderIncomplete,GroceryScopeRedirect) as exc:
     partial,partial_pages=self.scope_partial
     discovered=discovered|partial;seen=seen|partial_pages
     expected=self.scope_expected if self.scope_expected is not None else expected
     render_error=str(exc)
     if isinstance(exc,GroceryScopeRedirect):response_identity=self.last_response_identity
    if cache and render_error is None:
     snapshot=dict(version=1,scope_url=scope['url'],links=sorted(discovered),pages=sorted(seen),total=expected,count_changed=self.scope_count_changed,totals=self.scope_totals)
     response=requests.Response();response.status_code=200;response.url=scope['url'];response._content=json.dumps(snapshot).encode();response.encoding='utf-8';response.headers['Content-Type']='application/json';cache.put(snapshot_key,response)
   if self.category_listings and discovered and expected is None and not render_error:
    render_error='Public category total missing; listing completeness requires review'
   status='complete'
   if render_error or self.scope_count_changed or expected is not None and len(discovered)!=expected:
    status='review_required';issue=dict(scope_url=scope['url'],reported_total=expected,visible_products=len(discovered),pages=len(seen),reported_totals=list(self.scope_totals))
    if render_error:
     issue['render_error']=render_error
     issue['source_toolbar']=self.scope_total_text
     if response_identity:issue['response_identity']=response_identity
    self.coverage_issues.append(issue);self.log('GROCERY COVERAGE REVIEW: '+json.dumps(issue)+'; source discrepancy retained; no complete-catalog approval')
   for item in discovered:
    if scope not in urls.setdefault(item,[]):urls[item].append(scope)
   coverage.append(dict(scope_url=scope['url'],pages=len(seen),products=len(discovered),reported_total=expected if expected is not None else '',coverage_status=status))
   self.log('GROCERY SCOPE: '+str(index)+'/'+str(len(self.request['pages']))+' traversed; '+str(len(urls))+' distinct product URLs; '+status)
  self.coverage_status='review_required' if self.coverage_issues else 'complete'
  import csv
  coverage_dir=Path(self.g.get('__file__',__file__)).resolve().parent/'audit_reports'/STORE;coverage_dir.mkdir(parents=True,exist_ok=True)
  with (coverage_dir/(STORE+' - SCOPE COVERAGE.csv')).open('w',encoding='utf-8-sig',newline='') as stream:
   writer=csv.DictWriter(stream,fieldnames=['scope_url','pages','products','reported_total','coverage_status']);writer.writeheader();writer.writerows(coverage)
  covered={row['scope_url'] for row in coverage if row['coverage_status']=='complete'}
  preview_target=live_grocery_source_path() if self.category_listings else None
  from locked_store_rules import incomplete_product_reasons,record_incomplete_product
  for index,url in enumerate(urls,1):
   page=self.read_page(url)
   try:
    try:p=product(page,url)
    except ProductReviewRequired:
     original_page=page;self.force_fresh=True
     try:page=self.read_page(url)
     finally:self.force_fresh=False
     try:p=product(page,url)
     except ProductReviewRequired as exc:
      self.record_product_review(url,[original_page,page],str(exc));continue
    scopes=urls[url]
    if self.category_listings:
     p['owner_scope_url'],p['owner_category']=select_requested_listing(scopes,p)
     p['owner_scope_policy']='owner_category_listing'
     exclusion=category_listing_exclusion(p['owner_category'],p['name'],' > '.join(c['name'] for c in p['categories']))
     if exclusion:raise IncompleteProduct(exclusion)
    elif any(v.get('brand') for v in scopes):
     from naheed_brand_support import select_brand_category
     try:p['owner_scope_url'],p['owner_category']=select_brand_category(p,scopes)
     except ValueError as exc:raise IncompleteProduct(str(exc)) from exc
     p['owner_scope_policy']='owner_brand_search'
    else:
     scopes=urls[url];generic={'milk','nestle','cat food','dog food'}
     def key(value):
      import unicodedata
      return re.sub('[^a-z0-9]+',' ',unicodedata.normalize('NFKD',value).encode('ascii','ignore').decode().lower()).strip()
     exact=[v for v in scopes if key(v['label'])==key(p['manufacturer'])]
     specific=[v for v in scopes if key(v['label']) not in generic and key(v['label']) in key(p['name'])]
     candidates=exact or specific or scopes;groups={v['group'] for v in candidates}
     if len(groups)!=1:raise IncompleteProduct('Owner category scope conflicts across supplied pages; original source retained')
     p['owner_category']=next(iter(groups))
     if not scope_supported(p['owner_category'],p):raise IncompleteProduct('Search hit is outside the owner category purpose; source facts retained')
     p['owner_scope_url']=next(v['url'] for v in candidates if v['group']==p['owner_category'])
    reasons=incomplete_product_reasons(p)
    if not p['images']:reasons.append('No real source product image')
    if reasons:raise IncompleteProduct('; '.join(reasons))
   except IncompleteProduct as exc:
    raw=dict(title=norm(BeautifulSoup(page,'html.parser').h1.get_text()) if BeautifulSoup(page,'html.parser').h1 else '',_source_url=url,source_response_sha256=hashlib.sha256(page.encode()).hexdigest(),original_product_html=str(BeautifulSoup(page,'html.parser').select_one('main') or '')[:200000])
    record_incomplete_product(raw,BASE,STORE,self.g.get('__file__',__file__),[str(exc)]);self.log('GROCERY INCOMPLETE: '+url+'; '+str(exc));continue
   if not p['is_in_stock']:continue
   if p['id'] in self.products:raise ValueError('Repeated grocery source product ID')
   self.products[p['id']]=p
   if preview_target is not None and time.monotonic()>=next_preview:
    candidates=order_grocery_products((item for item in self.products.values() if item['owner_scope_url'] in covered),self.request['headings'])
    if candidates:
     partial=preview_target.with_suffix('.pending')
     partial.write_text(json.dumps(candidates,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
     partial.replace(preview_target)
     next_preview=time.monotonic()+300
   self.log('GROCERY PRODUCTS: '+str(index)+'/'+str(len(urls))+' checked; '+str(len(self.products))+' complete available products')
  if self.brand_proofs:(coverage_dir/(STORE+' - BRAND SCOPE PROOF.json')).write_text(json.dumps(self.brand_proofs,indent=2))
  if not self.products:raise ValueError('No complete sellable grocery products; incomplete receipts retained')
  if self.category_listings:return order_grocery_products(self.products.values(),self.request['headings'])
  return list(self.products.values())
 def record_product_review(self,url,pages,reason):
  import csv
  folder=Path(self.g.get('__file__',__file__)).resolve().parent/'audit_reports'/STORE
  folder.mkdir(parents=True,exist_ok=True);target=folder/(STORE+' - SOURCE PRODUCT REVIEW.csv')
  first=not target.exists()
  evidence=[dict(response_sha256=hashlib.sha256(page.encode()).hexdigest(),original_product_html=page) for page in pages]
  with target.open('a',encoding='utf-8-sig',newline='') as stream:
   writer=csv.writer(stream)
   if first:writer.writerow(['source_url','review_reason','export_status','original_source_responses_json'])
   writer.writerow([url,reason,'excluded_pending_review',json.dumps(evidence,ensure_ascii=False)])
  self.log('GROCERY PRODUCT REVIEW: '+url+'; '+reason+'; excluded; remaining products continue')
 def read(self,path):
  match=re.fullmatch(r'/wp-json/wc/store/v1/products/(\d+)',path)
  if not match or int(match[1]) not in self.products:raise ValueError('Unknown grocery product identity')
  return self.products[int(match[1])]

def write_grocery_metadata(path,g,provider):
 # Owner headings are the public Category; actual breadcrumbs remain evidence.
 from openpyxl import load_workbook
 from datetime import datetime,timezone
 book=load_workbook(path);sheet=book['Products'];headers={c.value:c.column for c in sheet[1]}
 request_path=Path(__file__).with_name('chotu-groceries-request.json')
 if not request_path.exists():request_path=Path(__file__).parent/'cloud/chotu-groceries-request.json'
 code=json.loads(request_path.read_text()).get('shop_code')
 if not isinstance(code,str) or not re.fullmatch(r'SE[0-9]{5}',code):raise ValueError('Grocery owner-confirmed shop code missing')
 fields=['shop_code','source_scope_coverage_status','source_scope_review_count','owner_scope_url','source_manufacturer','Category','website_category_path','website_category_source_url','website_category_status','website_category_checked_at','subcategory_source','subcategory_evidence','subcategory','brand_name']
 for key in fields:
  if key not in headers:headers[key]=sheet.max_column+1;sheet.cell(1,headers[key],key)
 byid={g['uid']('CP',BASE+'|'+str(p['id'])):p for p in provider.products.values()};stamp=datetime.now(timezone.utc).isoformat()
 for number in range(2,sheet.max_row+1):
  p=byid.get(str(sheet.cell(number,headers['product_id']).value))
  if p is None:raise ValueError('Grocery source/export identity mismatch')
  taxonomy=' > '.join(c['name'] for c in p['categories']);values=dict(shop_code=code,source_scope_coverage_status=provider.coverage_status,source_scope_review_count=len(provider.coverage_issues),owner_scope_url=p['owner_scope_url'],source_manufacturer=p['manufacturer'],Category=p['owner_category'],website_category_path=taxonomy,website_category_source_url=p['permalink'],website_category_status='verified_product_breadcrumb',website_category_checked_at=stamp,subcategory_source=p.get('owner_scope_policy','owner_supplied_scope'),subcategory_evidence='Owner-selected scope '+p['owner_scope_url']+'; actual source breadcrumb '+taxonomy+'; response SHA256 '+p['source_response_sha256'])
  values['subcategory']=p['categories'][-1]['name']
  values['brand_name']=source_brand_name(p['manufacturer'])
  for key,value in values.items():sheet.cell(number,headers[key],value)
 book.save(path);book.close()

def enable_chotu_groceries(g):
 original=g['_chotuapp_run_site_original']
 def run(base,name,template,log):
  if (urlsplit(base).hostname or '').removeprefix('www.')!='naheed.pk':return original(base,name,template,log)
  if name!=STORE:raise ValueError('Grocery source requires owner-selected shop identity')
  from woocommerce_source_support import export
  local=Path(__file__).parent
  grocery_template=local/'ChotuApp_Groceries_Template.xlsx'
  if not grocery_template.exists():grocery_template=local/'importer-files'/'ChotuApp_Groceries_Template.xlsx'
  provider=PublicCatalog(g,log,category_listings=True);export(g,BASE,STORE,grocery_template,log,provider=provider)
  write_grocery_metadata(g['OUT']/(STORE+' - REFRESH REVIEW.xlsx'),g,provider)
 g['_chotuapp_run_site_original']=run
