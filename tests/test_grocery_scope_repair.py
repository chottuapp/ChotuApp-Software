import tempfile,unittest
from pathlib import Path
from openpyxl import Workbook,load_workbook
from grocery_scope_repair import repair
from subcategory_inference_support import apply
from website_order_support import apply_order
SCOPE='https://www.naheed.pk/allproducts/?manufacturer=890'
class GroceryScopeRepairTests(unittest.TestCase):
 def test_final_sort_preserves_exact_brand_category_and_coverage_hold(self):
  row=dict(name='Dawn Garlic Croutons',Category='Snacks',source_url='https://www.naheed.pk/item',owner_scope_url='https://www.naheed.pk/catalogsearch/result/?q=Dawn',source_manufacturer='Dawn',subcategory_source='owner_brand_search',website_category_path='Groceries > Snacks',website_category_source_url='https://www.naheed.pk/item',website_category_status='verified_product_breadcrumb',website_category_checked_at='2026-11-14T00:00:00Z',source_scope_coverage_status='review_required',source_scope_review_count=34)
  apply_order([row]);self.assertEqual(row['subcategory_source'],'owner_brand_search');self.assertEqual(row['Category'],'Snacks');self.assertEqual(row['source_scope_review_count'],34)
 def test_final_sort_preserves_explicit_owner_heading(self):
  row=dict(product_id='p',name='Dawn Garlic Croutons',description='Croutons with wheat.',source_url='https://www.naheed.pk/item',owner_scope_url=SCOPE,subcategory_source='owner_supplied_scope',Category='Bread, Bakery & Pasta',source_scope_coverage_status='review_required',source_scope_review_count=4)
  apply_order([row]);self.assertEqual(row['Category'],'Bread, Bakery & Pasta');self.assertEqual(row['subcategory_source'],'owner_supplied_scope');self.assertEqual(row['source_scope_review_count'],4)
 def test_saved_category_repair_preserves_money_and_coverage_hold(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'source.xlsx';out=Path(tmp)/'fixed.xlsx';b=Workbook();s=b.active;s.title='Products'
   row=dict(Category='Croutons',owner_scope_url=SCOPE,source_url='https://www.naheed.pk/item',source_manufacturer='Dawn',subcategory_source='inferred_description',subcategory_evidence='old generic inference',source_scope_coverage_status='review_required',source_scope_review_count=4,**{'base_price (PKR)':200})
   s.append(list(row));s.append(list(row.values()));b.save(p);b.close();path,count=repair(p,out,'ChotuApp Groceries');self.assertEqual(count,1)
   b=load_workbook(path);s=b['Products'];r=dict(zip([c.value for c in s[1]],[c.value for c in s[2]]));b.close();self.assertEqual(r['Category'],'Bread, Bakery & Pasta');self.assertEqual(r['base_price (PKR)'],200);self.assertEqual(r['source_scope_review_count'],4);self.assertEqual(r['source_scope_coverage_status'],'review_required')
 def test_saved_brand_metadata_recovery_uses_retained_source_and_keeps_coverage_hold(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'source.xlsx';out=Path(tmp)/'fixed.xlsx';b=Workbook();s=b.active;s.title='Products'
   row=dict(Category='Wrong inferred label',owner_scope_url='https://www.naheed.pk/catalogsearch/result/?q=Rose+Petal',source_url='https://www.naheed.pk/item',source_manufacturer='Rose Petal',subcategory_source='inferred_description',subcategory_evidence='old inference',source_scope_coverage_status='review_required',source_scope_review_count=34,website_category_path='Home > Tissues',website_category_source_url='https://www.naheed.pk/item',website_category_status='verified_product_breadcrumb',**{'base_price (PKR)':200})
   s.append(list(row));s.append(list(row.values()));b.save(p);b.close();path,count=repair(p,out,'ChotuApp Groceries');self.assertEqual(count,1)
   b=load_workbook(path);s=b['Products'];r=dict(zip([c.value for c in s[1]],[c.value for c in s[2]]));b.close();self.assertEqual(r['Category'],'Tissues');self.assertEqual(r['subcategory_source'],'owner_brand_search');self.assertEqual(r['base_price (PKR)'],200);self.assertEqual(r['source_scope_review_count'],34)
   again,changes=repair(path,Path(tmp)/'again.xlsx','ChotuApp Groceries');self.assertEqual(changes,0);self.assertEqual(again,path)
 def test_existing_brand_marker_repairs_category_only_with_retained_breadcrumb(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'source.xlsx';out=Path(tmp)/'fixed.xlsx'
   row=dict(Category='Wrong label',owner_scope_url='https://www.naheed.pk/catalogsearch/result/?q=Rose+Petal',source_url='https://www.naheed.pk/item',source_manufacturer='Rose Petal',subcategory_source='owner_brand_search',subcategory_evidence='retained receipt',source_scope_coverage_status='review_required',source_scope_review_count=34,website_category_path='Home > Tissues',website_category_source_url='https://www.naheed.pk/item',website_category_status='verified_product_breadcrumb')
   for url in (row['source_url'],'https://www.naheed.pk/another-item'):
    row['website_category_source_url']=url
    book=Workbook();sheet=book.active;sheet.title='Products';sheet.append(list(row));sheet.append(list(row.values()));book.save(p);book.close()
    if url!=row['source_url']:
     with self.assertRaises(ValueError):repair(p,out,'ChotuApp Groceries')
    else:
     path,count=repair(p,out,'ChotuApp Groceries');self.assertEqual(count,1)
     book=load_workbook(path);sheet=book['Products'];fixed=dict(zip([c.value for c in sheet[1]],[c.value for c in sheet[2]]));book.close()
     self.assertEqual(fixed['Category'],'Tissues');self.assertEqual(fixed['source_scope_review_count'],34)
 def test_unknown_scope_does_not_bypass_inference(self):
  with self.assertRaises(ValueError):apply(dict(name='Serum',source_url='https://other.example/item',owner_scope_url=SCOPE,subcategory_source='owner_supplied_scope'))

class GroceryTraversalScopeTests(unittest.TestCase):
 def test_scope_change_remains_reviewable_and_foreign_navigation_stays_rejected(self):
  from urllib.parse import urlsplit
  from grocery_browser_support import ListingRenderIncomplete,verify_traversed_listing
  expected=urlsplit('https://www.naheed.pk/catalogsearch/result/?q=Nestle')
  verify_traversed_listing(urlsplit(expected.geturl()+'&p=2'),expected)
  with self.assertRaises(ListingRenderIncomplete):
   verify_traversed_listing(urlsplit('https://www.naheed.pk/catalogsearch/result/?q=Other'),expected)
  with self.assertRaises(ValueError):
   verify_traversed_listing(urlsplit('https://another.example/catalogsearch/result/?q=Nestle'),expected)

class GroceryMainCategoryTests(unittest.TestCase):
 def test_listing_heading_and_source_leaf_survive_sort_and_audit(self):
  from grocery_owner_scope import audit
  url='https://www.naheed.pk/example-product'
  row={'name':'Frozen Chicken Breast','Category':'Chicken/Frozens','subcategory':'Frozen Chicken','source_url':url,
       'owner_scope_url':'https://www.naheed.pk/groceries-pets/frozen-food-ice-cream',
       'website_category_path':'Groceries & Pets > Frozen > Frozen Chicken',
       'website_category_status':'verified_product_breadcrumb',
       'website_category_source_url':url,'subcategory_source':'owner_category_listing',
       'source_scope_coverage_status':'complete','source_scope_review_count':0}
  original=dict(row)
  apply_order([row])
  self.assertEqual(audit(row,original),[])
  self.assertTrue(audit(dict(row,subcategory='Snacks'),original))
  self.assertTrue(audit(row,dict(original,source_scope_coverage_status='review_required')))

 def test_exact_brand_or_blank(self):
  from chotu_groceries_source_support import source_brand_name
  self.assertEqual(source_brand_name('  Rose Petal  '),'Rose Petal')
  for value in (None,'Unbranded','No Brand','N/A'):
   self.assertEqual(source_brand_name(value),'')

 def test_beef_mutton_veal_exclusion_is_limited_to_owner_category(self):
  from chotu_groceries_source_support import category_listing_exclusion
  for title,breadcrumb in [('Beef patties','Frozen > Burger Patties'),('Mutton kebab','Frozen > Kababs'),('Veal cuts','Frozen > Veal')]:
   self.assertTrue(category_listing_exclusion('Chicken/Frozens',title,breadcrumb))
   self.assertIsNone(category_listing_exclusion('Snacks',title,breadcrumb))
  self.assertIsNone(category_listing_exclusion('Chicken/Frozens','Chicken breast','Fresh > Meat & Poultry > Chicken'))
  self.assertIsNone(category_listing_exclusion('Chicken/Frozens','Frozen garden peas','Frozen > Fruits & Vegetables'))
  self.assertIsNone(category_listing_exclusion('Chicken/Frozens','Frozen prawns','Frozen > Seafood'))

 def test_requested_types_keep_scope_without_guessing_product_purpose(self):
  from chotu_groceries_source_support import requested_category_type,select_requested_listing
  self.assertTrue(requested_category_type('Snacks','Chocolate Cupcakes','Bread & Bakery > Cakes'))
  self.assertFalse(requested_category_type('Fruits','Apple Juice','Fresh Products > Fruits'))
  self.assertFalse(requested_category_type('Chicken/Frozens','Beef Burger Patties','Frozen > Burger Patties'))
  self.assertTrue(requested_category_type('Chicken/Frozens','Frozen Fish Fillet','Frozen > Seafood'))
  self.assertFalse(requested_category_type('Baby Products','Toy Car','Baby Gear'))
  dairy={'url':'https://www.naheed.pk/groceries-pets/dairy','group':'Dairy Eggs','also_groups':['Beverages']}
  self.assertEqual(select_requested_listing([dairy],{'name':'Chocolate Milk','categories':[{'name':'Milk & Dairy Drinks'}]})[1],'Beverages')

 def test_export_groups_category_then_verified_brand(self):
  from chotu_groceries_source_support import order_grocery_products
  rows=[dict(owner_category=group,manufacturer=brand) for group,brand in [('Snacks','Z'),('Fruits','A'),('Snacks',''),('Snacks','B')]]
  ordered=order_grocery_products(rows,['Fruits','Snacks'])
  self.assertEqual([r['manufacturer'] for r in ordered],['A','B','Z',''])

 def test_exact_category_breadcrumb_covers_products_outside_example_names(self):
  from chotu_groceries_source_support import matches_category_listing
  scope={'url':'https://www.naheed.pk/health-beauty/skin-care','group':'Personal Care','label':'Skin Care'}
  self.assertTrue(matches_category_listing(scope,'Personal Care','Hydrating face serum','Health & Beauty > Skin Care > Serums'))
  self.assertFalse(matches_category_listing(scope,'Personal Care','Winter sweater','Fashion > Sweaters'))
  frozen={'url':'https://www.naheed.pk/groceries-pets/frozen-food-ice-cream','group':'Chicken/Frozens','label':'Frozen'}
  self.assertFalse(matches_category_listing(frozen,'Chicken/Frozens','Veal strips','Groceries & Pets > Frozen'))
