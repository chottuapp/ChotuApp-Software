"""Additive fetch requests before the owner supplies shop codes."""
import concurrent.futures,json,os,re,hashlib
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit
from runtime import validate_site
from requested_stores import probe as source_probe,root_lane,gh
from source_research import publish
ROOT=Path(__file__).resolve().parents[1]
REPO='chottuapp/ChotuApp-Software'

def validate(request, *, skip_paused=False):
 if not re.fullmatch(r'new\d{8}',request.get('request_id','')):raise ValueError('Dated request identity required')
 stores=request.get('stores',[])
 if not 1<=len(stores)<=24:raise ValueError('Bounded store list required')
 from locked_store_rules import owner_paused
 confirmed=json.loads((ROOT/'cloud/confirmed-shop-codes.json').read_text())
 names=set();hosts=set();result=[]
 for raw in stores:
  if skip_paused and owner_paused(raw.get('name'),raw.get('url')):continue
  site=validate_site(raw,resolve=False);host=urlsplit(site['url']).hostname.removeprefix('www.')
  if not site['url'].startswith('https://') or raw.get('shop_code') not in (None,'',confirmed.get(site['name'])):raise ValueError('HTTPS stores with pending or owner-confirmed shop codes only')
  if site['name'] in names or host in hosts or owner_paused(site['name'],site['url']):raise ValueError('Duplicate or owner-paused source')
  if request.get('shop_codes_pending_owner') is False and (not raw.get('shop_code') or raw['shop_code']!=confirmed.get(site['name'])):raise ValueError('Owner-confirmed shop code missing or conflicting')
  names.add(site['name']);hosts.add(host);result.append(site)
 return result

def key(site):return 'src'+hashlib.sha256(urlsplit(site['url']).hostname.removeprefix('www.').encode()).hexdigest()[:12]

def plan(request,stores,observations,runs):
 prefix='requested-'+request['request_id']+'-';already=set()
 for run in runs:
  lane=root_lane(run,runs)
  if lane and lane.startswith(prefix):already.update(s['name'] for s in stores if key(s) in lane.split('-'))
 ready={o['name'] for o in observations if o.get('status')=='supported' and o.get('provider') in ('shopify','alfateh_public','rungrez_public','mansab_public')}
 groups=[]
 for i in range(0,len(stores),2):
  selected=[s for s in stores[i:i+2] if s['name'] in ready-already]
  if selected:groups.append(dict(runner_group=prefix+str(i//2+1)+'-'+'-'.join(key(s) for s in selected),stores=selected))
 return groups,already

def saved_recovery(request,stores,runs,fetch,*,expected_lane=None):
 recovery=request.get('saved_recovery')
 if not recovery:return None
 parent=str(recovery['run_id']);site=next((s for s in stores if s['name']==recovery['store']),None)
 if not parent.isdigit() or site is None:raise ValueError('Invalid additive recovery request')
 run=next((r for r in runs if str(r['databaseId'])==parent),None)
 if run is None:raise ValueError('Saved source run is outside the visible history')
 lane=root_lane(run,runs)
 if not lane or (lane!=expected_lane if expected_lane else not lane.startswith('requested-'+request['request_id']+'-') or key(site) not in lane.split('-')):
  raise ValueError('Checkpoint does not belong to the requested store')
 if any(int(r['databaseId'])>int(parent) and root_lane(r,runs)==lane for r in runs):
  return dict(store=site['name'],status='newer_run_retained',parent_run=parent)
 if run['status']!='completed' or run['conclusion']!='failure':raise ValueError('Only a completed failed run can be recovered')
 data=json.loads(fetch('api',f'repos/{REPO}/actions/runs/{parent}/artifacts?per_page=100'))
 checkpoint=any(a['name']=='chotuapp-checkpoint' and not a.get('expired') for a in data['artifacts'])
 if not checkpoint and not (expected_lane and recovery.get('allow_fresh_if_missing') is True):
  return dict(store=site['name'],status='checkpoint_unavailable',parent_run=parent)
 restore=['-f','resume_run_id='+parent,'-f','partition_resume=true'] if checkpoint else []
 fetch('workflow','run','cloud-fetch.yml','--repo',REPO,'--ref','main',
       '-f','stores='+json.dumps([site]),'-f','runner_group='+lane,
       '-f','continuation_parent='+parent,*restore,
       '-f','minutes=300','-f','save_checkpoint=true',
       '-f','auto_continue_limit=6','-f','auto_continue_once=false')
 return dict(store=site['name'],status='checkpoint_dispatched' if checkpoint else 'fresh_dispatched',parent_run=parent)

def fresh_recoveries(request,runs,fetch):
 from fresh804_dispatch import lane_prefix,planned_groups,selected_sites
 targets=request.get('fresh_recoveries',[])
 if not targets:return []
 if len(targets)>6 or len({item['store'] for item in targets})!=len(targets):raise ValueError('Invalid fresh recovery scope')
 release=json.loads((ROOT/'cloud/audit804-release.json').read_text())
 registry=json.loads((ROOT/'cloud/fetch-update-release.json').read_text())['fresh_stores']
 groups=planned_groups(selected_sites(registry,release),release)
 lanes={site['name']:(lane_prefix(release)+str(index),site)
        for index,group in enumerate(groups,1) for site in group}
 records=[]
 for item in targets:
  lane,site=lanes[item['store']]
  try:records.append(saved_recovery({'saved_recovery':item},[site],runs,fetch,expected_lane=lane))
  except ValueError as exc:records.append(dict(store=item['store'],status='held',reason=str(exc)))
 return records

from next_public_support import public_next_product_state

def probe(site):
 result=source_probe(site)
 if result.get('status')!='adapter_required' and not (result.get('status')=='source_blocked' and any(o.get('path')=='' and o.get('status')==200 for o in result.get('observations',[]))):return result
 # Bounded public evidence for an unknown storefront, never a guessed adapter.
 import requests
 from urllib.robotparser import RobotFileParser
 from bs4 import BeautifulSoup
 from source_research import clean_html,public_url
 try:
  agent='ChotuAppRequestedStoreCheck/1.0';base=site['url'].rstrip('/')
  session=requests.Session();session.headers['User-Agent']=agent
  robots=RobotFileParser();response=session.get(base+'/robots.txt',timeout=30)
  if response.status_code==404:robots.parse([])
  else:response.raise_for_status();robots.parse(response.text.splitlines())
  if not robots.can_fetch(agent,base+'/'):raise ValueError('Public robots rule disallows homepage')
  response=session.get(base+'/',timeout=30);response.raise_for_status()
  if (urlsplit(response.url).hostname or '').removeprefix('www.')!=urlsplit(base).hostname.removeprefix('www.'):raise ValueError('Foreign storefront redirect')
  if len(response.content)>5*1024*1024:raise ValueError('Homepage exceeds diagnostic bound')
  soup=BeautifulSoup(response.text,'html.parser')
  result['public_homepage_html']=clean_html(response.text)
  result['public_script_paths']=[public_url(__import__('urllib.parse',fromlist=['urljoin']).urljoin(response.url,s['src'])) for s in soup.select('script[src]')][:25]
  result['public_page_title']=soup.title.get_text(' ',strip=True) if soup.title else ''
  from urllib.parse import urljoin
  import time
  def public_read(url):
   if (urlsplit(url).hostname or '').removeprefix('www.')!=urlsplit(base).hostname.removeprefix('www.') or not robots.can_fetch(agent,url):raise ValueError('Unapproved public diagnostic URL')
   time.sleep(1.5);r=session.get(url,timeout=30);r.raise_for_status()
   if len(r.content)>3*1024*1024:raise ValueError('Diagnostic response exceeds bound')
   return r
  product_link=next((urljoin(base,a['href']) for a in soup.select('a[href]') if a['href'].startswith(('/product/','/products/'))),None)
  if product_link:
   detail=public_read(product_link);detail_soup=BeautifulSoup(detail.text,'html.parser')
   result['public_product_page']={'url':product_link,'html':clean_html(detail.text),'structured':[],'hydration_products':[]}
   for node in detail_soup.select('script[type="application/ld+json"]'):
    try:result['public_product_page']['structured'].append(json.loads(node.get_text()))
    except ValueError:pass
   result['public_product_page'].update(public_next_product_state(detail.text))
   if urlsplit(base).hostname.removeprefix('www.')=='mansabpk.com':
    from mansab_source_support import normalize
    from urllib.parse import urlencode
    product=normalize(detail.text,product_link,public_read(base+'/api/products?'+urlencode({'slug':urlsplit(product_link).path.rstrip('/').rsplit('/',1)[-1]})).json())
    result.update(status='supported',provider='mansab_public',verified_sample={'id':product['id'],'variants':len(product['variants']),'available_variants':sum(v['available'] for v in product['variants'])})
   if urlsplit(base).hostname.removeprefix('www.')=='rungrez.com.pk':
    from rungrez_source_support import normalize
    product=normalize(detail.text,product_link)
    result.update(status='supported',provider='rungrez_public',verified_sample={'id':product['id'],'variants':len(product['variants']),'available_variants':sum(v['available'] for v in product['variants'])})
   if urlsplit(base).hostname.removeprefix('www.')=='alfatehgarments.com':
    from alfateh_source_support import normalize
    product=normalize(detail.text,product_link)
    result.update(status='supported',provider='alfateh_public',verified_sample={'id':product['id'],'variants':len(product['variants']),'available_variants':sum(v['available'] for v in product['variants'])})
   scripts=[urljoin(product_link,t['src']) for t in detail_soup.select('script[src]') if '/app/' in t['src'] and ('page-' in t['src'] or 'layout-' in t['src'])]
   result['public_client_route_clues']=[]
   for script in scripts[:3]:
    if not robots.can_fetch(agent,script):continue
    text=public_read(script).text
    for match in re.finditer(r'/api/[A-Za-z0-9_/?=&${}.:-]+',text):
     context=text[max(0,match.start()-100):match.end()+160]
     if not re.search(r'token|secret|authorization|password|session|email|phone',context,re.I):result['public_client_route_clues'].append(context[:400])

 except (requests.RequestException,ValueError) as exc:result['inspection_error']=str(exc)[:300]
 return result

def main():
 import argparse
 parser=argparse.ArgumentParser()
 parser.add_argument("--request",type=Path,default=ROOT/"cloud/new-store-fetch-request.json")
 request=json.loads(parser.parse_args().request.read_text());stores=validate(request,skip_paused=True)
 if 'dispatch_stores' in request:
  names=request['dispatch_stores']
  if not isinstance(names,list) or not names or len(set(names))!=len(names) or not set(names)<={site['name'] for site in request['stores']}:raise ValueError('Dispatch requires unique registered additive stores')
  stores=[site for site in stores if site['name'] in names]
 report=dict(run_id=os.environ['GITHUB_RUN_ID'],request_id=request['request_id'],checked_utc=datetime.now(timezone.utc).isoformat(),shop_codes='Pending owner; blank in exports' if request.get('shop_codes_pending_owner',True) else 'Owner confirmed; applied by Rule804 delivery',stores=[],groups=[],status='checking')
 def save():
  report['checked_utc']=datetime.now(timezone.utc).isoformat();publish(report,branch='requested-store-reports')
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:report['stores']=list(pool.map(probe,stores))
 save()
 runs=json.loads(gh('run','list','--repo',REPO,'--workflow','cloud-fetch.yml','--limit','200','--json','databaseId,displayTitle,status,conclusion'))
 groups,already=plan(request,stores,report['stores'],runs);report['already_dispatched']=sorted(already)
 if request.get('saved_recovery'):report['saved_recovery']=saved_recovery(request,stores,runs,gh);save()
 if request.get('fresh_recoveries'):report['fresh_recoveries']=fresh_recoveries(request,runs,gh);save()
 for group in groups:
  gh('workflow','run','cloud-fetch.yml','--repo',REPO,'--ref','main','-f','stores='+json.dumps(group['stores']),'-f','runner_group='+group['runner_group'],'-f','minutes=300','-f','save_checkpoint=true','-f','auto_continue_limit=6','-f','auto_continue_once=false')
  report['groups'].append(dict(group,status='dispatched'));save()
 report['status']='dispatch_complete';save()
 print(json.dumps(report))
if __name__=='__main__':main()
