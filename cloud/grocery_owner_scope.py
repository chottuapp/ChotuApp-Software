"""Validate the owner's explicit grocery category mapping independently of inference."""
import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
STORE='ChotuApp Groceries'
@lru_cache(maxsize=1)
def categories():
 r=json.loads(Path(__file__).with_name('chotu-groceries-request.json').read_text())
 return {p['url']:p['group'] for p in r['pages']}
@lru_cache(maxsize=1)
def listing_categories():
 r=json.loads(Path(__file__).with_name('chotu-groceries-categories.json').read_text())
 return {p['url']:set((p['group'],*p.get('also_groups',()))) for p in r['pages']}

def authorized_category(row):
 if row.get('subcategory_source')=='owner_category_listing':
  url=str(row.get('source_url') or '')
  part=urlsplit(url);label=row.get('Category');allowed=listing_categories().get(row.get('owner_scope_url'),set())
  breadcrumb=str(row.get('website_category_path') or '').rsplit(' > ',1)[-1]
  if (part.scheme!='https' or part.netloc!='www.naheed.pk' or label not in allowed
      or not breadcrumb or row.get('subcategory')!=breadcrumb
      or row.get('website_category_status')!='verified_product_breadcrumb'
      or row.get('website_category_source_url')!=url):raise ValueError('Exact category listing or product breadcrumb evidence missing')
  return label
 if row.get('subcategory_source')=='owner_brand_search':
  from naheed_brand_support import authorized_brand_category
  return authorized_brand_category(row)
 url=str(row.get('source_url') or '');scope=str(row.get('owner_scope_url') or '');expected=categories().get(scope)
 if urlsplit(url).scheme!='https' or (urlsplit(url).hostname or '').removeprefix('www.')!='naheed.pk' or not expected or row.get('Category')!=expected or row.get('subcategory_source')!='owner_supplied_scope':raise ValueError('Owner grocery category/source scope missing or changed')
 return expected

def audit(row,source):
 if not source or (urlsplit(str(source.get('source_url') or '')).hostname or '').removeprefix('www.')!='naheed.pk':return None
 if source.get('source_scope_coverage_status')!='complete' or source.get('source_scope_review_count',0)!=0:return ['Grocery source coverage unresolved; complete-catalog approval held']
 try:expected=authorized_category(source)
 except ValueError:return ['Owner grocery category/source scope requires review']
 if row.get('source_url')!=source.get('source_url') or row.get('Category')!=expected:return ['Export Category differs from owner grocery scope']
 if source.get('subcategory_source')=='owner_category_listing':
  from chotu_groceries_source_support import category_listing_exclusion,requested_category_type,source_brand_name
  if not requested_category_type(expected,str(source.get('name') or ''),str(source.get('website_category_path') or '')):
   return ['Product type outside the requested grocery checklist']
  exclusion=category_listing_exclusion(expected,str(source.get('name') or ''),str(source.get('website_category_path') or ''))
  if exclusion:return [exclusion]
  if 'brand_name' in source and (row.get('brand_name') or '')!=source_brand_name(source.get('source_manufacturer')):
   return ['Export brand name differs from verified Naheed manufacturer']
  try:authorized_category(row)
  except ValueError:return ['Export subcategory differs from exact supplier breadcrumb']
  if any(row.get(k)!=source.get(k) for k in ('owner_scope_url','website_category_path','subcategory')):
   return ['Export differs from exact category listing evidence']
 if source.get('subcategory_source')=='owner_brand_search':
  if any(row.get(k)!=source.get(k) for k in ('owner_scope_url','source_manufacturer','website_category_path','website_category_source_url','subcategory_source')):return ['Export differs from exact Naheed brand/category evidence']
 return []
