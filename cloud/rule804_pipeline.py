"""Automated Rule 804 preservation/classification checks for the fresh 26-store batch."""
import csv,hashlib,importlib.util,json,re,shutil,sys
from datetime import datetime,timezone
from pathlib import Path
from decimal import Decimal,InvalidOperation
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from subcategory_inference_support import infer
from reviewed804_repairs import roots,description as repair_description
from hold804_repairs import category as hold_category,description as hold_description
EXCLUDED={'LAAM','Khaadi','Sapphire'}
def toolkit():
    spec=importlib.util.spec_from_file_location('rule804_xml_tools',ROOT/'catalog-tools/complete_rule804_batch.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def process(source,out,store,codes,*,mobile_khaadi=False,approved_original=False):
    if approved_original and store not in EXCLUDED:raise ValueError('Original approval only covers LAAM, Khaadi and Sapphire')
    if store in EXCLUDED and not (approved_original or mobile_khaadi and store=='Khaadi'):raise ValueError('Excluded store cannot enter fresh Rule 804 pipeline')
    if mobile_khaadi and store!='Khaadi':raise ValueError('Mobile approval is only for Khaadi')
    tools=toolkit();book=load_workbook(source,read_only=True,data_only=False);patches={};warnings=[];ids=set();count=0;stamp=datetime.now(timezone.utc).isoformat()
    try:
        if not {'Products','Product Images','Option Groups','Options','Variant Combinations'}<=set(book.sheetnames):raise ValueError('Required template sheets missing')
        sheet=book['Products'];rows=sheet.iter_rows(values_only=True);headers=next(rows);indices={h:i+1 for i,h in enumerate(headers)}
        if list(headers[:3])!=['shop_code','product_id','Category']:raise ValueError('Locked Rule 804 schema mismatch')
        catalogue=roots(dict(zip(headers,v)) for v in sheet.iter_rows(min_row=2,values_only=True))
        required={'name','description','base_price (PKR)','source_url','subcategory_source','subcategory_evidence','subcategory_checked_at'}
        if not required<=set(headers):raise ValueError('Required description/category evidence fields missing')
        for number,values in enumerate(rows,2):
            if not any(v is not None for v in values):continue
            row=dict(zip(headers,values));branding_changes={}
            from retailer_branding_support import applies as branding_applies,customer_fields
            if branding_applies(row.get('source_url')):
                cleaned=customer_fields(row['source_url'],row.get('name'),row.get('description'))
                branding_changes={k:cleaned[k] for k in ('name','description') if row.get(k)!=cleaned[k]}
                row.update(branding_changes)
            pid=row['product_id'];count+=1
            if mobile_khaadi or approved_original:
                from urllib.parse import urlsplit
                source_url=urlsplit(str(row.get('source_url') or ''))
                hosts={'Khaadi':{'pk.khaadi.com'},'Sapphire':{'pk.sapphireonline.pk'},'LAAM':{'laam.com','www.laam.com'}}[store]
                if source_url.scheme!='https' or source_url.hostname not in hosts:raise ValueError('Approved original store requires matching Pakistan product source URLs')
            if not pid or str(pid) in ids:raise ValueError('Missing or duplicate product ID')
            ids.add(str(pid))
            try:price=Decimal(str(row['base_price (PKR)']))
            except (InvalidOperation,TypeError):raise ValueError('Invalid positive product price')
            if not price.is_finite() or price<=0:raise ValueError('Invalid positive product price')
            description,description_repair=repair_description(row,store,catalogue)
            description,hold_reason=hold_description(dict(row,description=description),store)
            if hold_reason:description_repair=hold_reason
            if description_repair:warnings.append({'product_id':pid,'issue':description_repair,'repair_kind':'description'})
            capacity_issue=False
            changes=dict(branding_changes);code=codes.get(store)
            if code and row.get('shop_code')!=code:changes['shop_code']=code
            if not code and row.get('shop_code'):raise ValueError('Unconfirmed shop code; held for review')
            old=str(row.get('Category') or '');label=old
            if row.get('subcategory_source')=='owner_brand_search':
                from naheed_brand_support import authorized_brand_category
                label=authorized_brand_category(row)
            if str(row.get('subcategory_source') or '').lower() not in ('manual','owner','manual_override','owner_brand_search','owner_category_listing'):
                result=hold_category(dict(row,description=description),store) or tools.extra_category(dict(row,description=description)) or infer(row.get('name'),description)
                if row.get('website_category_status')=='verified_product_breadcrumb' and re.search(r'(?i)\bunstitched\b',str(row.get('website_category_path') or '')) and re.search(r'(?i)\bshirt\s*&\s*trouser\s+\d+(?:\.\d+)?\s*m\b',description):
                    result=('Unstitched Suits','verified_product_breadcrumb',str(row['website_category_path'])+'; supplied shirt and trouser fabric length retained')
                if re.search(r'(?i)\bshirt\s*&\s*trouser\s+[2-9](?:\.\d+)?\s*m\b',description) and not re.search(r'(?i)\bunstitched\b',str(row.get('website_category_path') or '')):
                    result=('Suit Fabric Sets','inferred_source_fabric_length','Shirt and trouser fabric supplied by metre: '+description[:250])
                if row.get('website_category_status')=='verified_product_breadcrumb' and re.search(r'(?i)\bstitched\b',str(row.get('website_category_path') or '')) and re.search(r'(?i)\bkameez\b',description) and re.search(r'(?i)\bshalwar\b',description):
                    result=('Kameez Shalwar Sets','verified_product_breadcrumb',str(row['website_category_path'])+'; source identifies both kameez and shalwar')
                if result is None and not old and re.match(r'(?i)^SHAWL[-_]',str(row.get('sku') or '')) and re.search(r'(?i)velvet|shawl',description):
                    result=('Shawls','inferred_source_sku','Explicit source SKU: '+str(row['sku'])+'; source textile description retained')
                if result:
                    label,origin,quote=result
                    if label!=old:changes.update(Category=label,subcategory_source=origin,subcategory_evidence=quote,subcategory_checked_at=stamp)
            if str(row.get('subcategory_source') or '').lower() not in ('manual','owner','manual_override','owner_supplied_scope','owner_brand_search','owner_category_listing'):
                from sold_object_category_support import correct_audience_category
                audience_label=correct_audience_category(row,label)
                if audience_label!=label:
                    label=audience_label
                    changes.update(Category=label,subcategory_source='source_audience_correction',subcategory_evidence='Explicit source audience only; unknown or conflicting audience remains neutral.',subcategory_checked_at=stamp)
            if not label:warnings.append({'product_id':pid,'issue':'Ambiguous product category retained blank'})
            from description_readability import format_description
            from electronics_description_support import electronic,format_electronics
            electronics=electronic(store,label)
            if electronics and row.get('warranty_months (agar ho)') and not re.search(r'\bwarranty\b',description,re.I):description+='\nWarranty: '+str(row['warranty_months (agar ho)'])+' months.'
            from product_description_support import retained_text
            editorial_source=tools.tidy_description(retained_text(description))
            polished=format_electronics(editorial_source) if electronics else editorial_source
            from product_description_support import render_description,numeric_facts
            from product_description_support import DescriptionCapacityError
            try:polished=render_description(polished,name=str(row.get('name') or ''),category=label)
            except DescriptionCapacityError:
                polished=str(row.get('description') or '')
                capacity_issue=True
                warnings.append({'product_id':pid,'issue':'Description exceeds Excel cell capacity','repair_kind':'description_capacity'})
            if branding_applies(row.get('source_url')):
                from retailer_branding_support import clean as clean_branding
                polished=clean_branding(polished)
            before_numbers=numeric_facts(description);after_numbers=numeric_facts(polished)
            allowed_numbers=before_numbers|numeric_facts(row.get('name'))
            if not capacity_issue and (not before_numbers<=after_numbers or not after_numbers<=allowed_numbers):raise ValueError('Description numeric facts changed for '+str(pid)+'; missing='+str(sorted(before_numbers-after_numbers))+'; added='+str(sorted(after_numbers-allowed_numbers)))
            overview=tools.product_overview(row,label)
            lead=str(row.get('name') or '')+'.'
            # Product-specific source prose is rendered above; do not pad it with a category sentence.
            if not description.strip():warnings.append({'product_id':pid,'issue':'Missing description; source review required'})
            if polished!=str(row.get('description') or ''):changes['description']=polished
            for key,value in changes.items():patches[get_column_letter(indices[key])+str(number)]=value
        if not count:raise ValueError('Empty catalog')
        for name in ('Product Images','Option Groups','Options','Variant Combinations'):
            iterator=book[name].iter_rows(values_only=True);labels=next(iterator)
            if 'product_id' not in labels:continue
            col=labels.index('product_id')
            for values in iterator:
                if values[col] is not None and str(values[col]) not in ids:raise ValueError('Orphan product reference in '+name)
    finally:book.close()
    out.parent.mkdir(parents=True,exist_ok=True);temporary=out.with_name(out.stem+'.pending.xlsx')
    if patches:
        part=tools.patch_sheet(source,temporary,patches);tools.verify(source,temporary,part,patches)
    else:shutil.copy2(source,temporary)
    temporary.replace(out)
    return {'store':store,'name':out.name,'products':count,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'bytes':out.stat().st_size,'patched_cells':len(patches),'warnings':warnings,'rule804':'automated evidence-bound pass; unresolved evidence retained for review','preservation':'Unaffected XLSX parts and Products cells verified unchanged; formulas, prices, stock, variants, image links and source order preserved'}

def run(source_dir,out_dir):
    source_dir=Path(source_dir);out_dir=Path(out_dir);out_dir.mkdir(parents=True,exist_ok=True)
    codes=json.loads((ROOT/'cloud/confirmed-shop-codes.json').read_text());registry=json.loads((ROOT/'cloud/fetch-update-release.json').read_text())['fresh_stores'];allowed={s['name'] for s in registry}-EXCLUDED
    manifest_path=out_dir/'manifest.json'
    try:previous={x['name']:x for x in json.loads(manifest_path.read_text())['files']}
    except (OSError,ValueError,KeyError):previous={}
    files=[];held=[]
    revision=hashlib.sha256(Path(__file__).read_bytes()+(ROOT/'subcategory_inference_support.py').read_bytes()+(ROOT/'catalog-tools/complete_rule804_batch.py').read_bytes()+(ROOT/'cloud/confirmed-shop-codes.json').read_bytes()).hexdigest()
    for source in sorted(source_dir.glob('*.xlsx')):
        if source.stem not in allowed:continue
        sha=hashlib.sha256(source.read_bytes()).hexdigest();old=previous.get(source.name);out=out_dir/source.name
        if old and old.get('source_sha256')==sha and old.get('pipeline_revision')==revision and out.is_file() and hashlib.sha256(out.read_bytes()).hexdigest()==old['sha256']:files.append(old);continue
        try:record=process(source,out,source.stem,codes);record['pipeline_revision']=revision;files.append(record)
        except Exception as exc:
            out.unlink(missing_ok=True);held.append({'store':source.stem,'error':str(exc)});print('RULE804 HELD:',source.stem,str(exc),flush=True)
    # Manifest is the upload allowlist; reports remain in GitHub artifacts, never Drive.
    manifest={'files':files,'held':held,'checked_utc':datetime.now(timezone.utc).isoformat()};tmp=out_dir/'manifest.pending';tmp.write_text(json.dumps(manifest,indent=2),encoding='utf-8');tmp.replace(manifest_path)
    print('RULE804 AUTOMATED:',len(files),'verified outputs;',len(held),'held',flush=True);return manifest
if __name__=='__main__':run(sys.argv[1],sys.argv[2])
