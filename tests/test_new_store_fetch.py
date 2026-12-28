import copy,json,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from new_store_fetch import key,plan,ROOT,saved_recovery,validate
class NewStoreFetchTests(unittest.TestCase):
 def test_owner_confirmed_codes_match_registered_domains(self):
  r=json.loads((ROOT/'cloud/new-store-fetch-request.json').read_text());codes=json.loads((ROOT/'cloud/confirmed-shop-codes.json').read_text())
  self.assertFalse(r['shop_codes_pending_owner'])
  self.assertEqual([s['shop_code'] for s in r['stores']],['SE'+str(i) for i in range(10069,10085)])
  for s in r['stores']:self.assertEqual(codes[s['name']],s['shop_code'])
  with patch("locked_store_rules.OWNER_PAUSED_STORES",set()),patch("locked_store_rules.OWNER_PAUSED_HOSTS",set()):
   self.assertEqual(len(validate(r)),16)
 def test_observed_throttled_sources_resume_with_bounded_pacing(self):
  from fast_fetch_support import source_policy
  for host in ('toyzone.pk','www.toyzone.pk','makeupgallery.pk','www.makeupgallery.pk'):
   self.assertEqual(source_policy(host),(2.5,1))
 def setUp(self):
  self.request=json.loads((ROOT/'cloud/new-store-fetch-request.json').read_text())
  # The historical fixture predates the current Toynix pause.
  with patch('locked_store_rules.OWNER_PAUSED_STORES',set()),patch('locked_store_rules.OWNER_PAUSED_HOSTS',set()):
   self.stores=validate(self.request)
  self.observations=[dict(name=s['name'],status='supported',provider='shopify') for s in self.stores]
 def test_sixteen_exact_sources_export_no_invented_codes(self):
  self.assertEqual(len(self.stores),16)
  groups,already=plan(self.request,self.stores,self.observations,[])
  self.assertEqual(len(groups),8);self.assertFalse(already)
  self.assertTrue(all('shop_code' not in s for g in groups for s in g['stores']))
 def test_reruns_and_continuations_cannot_duplicate_existing_stores(self):
  groups,_=plan(self.request,self.stores,self.observations,[])
  runs=[dict(databaseId=1,displayTitle='Cloud group '+groups[0]['runner_group'],status='completed'),dict(databaseId=2,displayTitle='Automatic continuation of 1',status='in_progress'),dict(databaseId=3,displayTitle='Cloud group unrelated-existing-run',status='in_progress')]
  remaining,already=plan(self.request,self.stores,self.observations,runs)
  self.assertEqual(already,{'Toyzone','Toynix'});self.assertEqual(len(remaining),7)
 def test_only_supported_exact_sources_start_and_later_registration_is_additive(self):
  observations=copy.deepcopy(self.observations);observations[1]['status']='source_blocked'
  first,_=plan(self.request,self.stores,observations,[])
  runs=[dict(databaseId=1,displayTitle='Cloud group '+first[0]['runner_group'],status='completed')]
  remaining,_=plan(self.request,self.stores,self.observations,runs)
  self.assertEqual(remaining[0]['stores'],[self.stores[1]])
 def test_bad_source_duplicate_and_invented_code_rejected(self):
  self.request['stores']=[self.request['stores'][0]]
  for change in ({'shop_code':'SE123'},{'url':'https://localhost/'},{'name':'Axis PK'},{'url':'https://www.toyzone.pk/private'}):
   r=copy.deepcopy(self.request);r['stores'][0].update(change)
   with self.assertRaises(ValueError):validate(r)

 def test_current_pending_request_and_owner_pause_policy(self):
  request=json.loads((ROOT/'cloud/pending-store-fetch-request.json').read_text())
  stores=validate(request,skip_paused=True)
  self.assertEqual({site['name'] for site in stores},{site['name'] for site in request['stores']}-{'OrderNation'})
  self.assertTrue(all('shop_code' not in site for site in stores))
  request['stores'][0]={'name':'Toynix','url':'https://www.toynix.pk/'}
  with self.assertRaisesRegex(ValueError,'owner-paused'):
   validate(request)

 def test_saved_recovery_partitions_only_requested_store_and_is_idempotent(self):
  site={'name':'OrderNation','url':'https://www.ordernation.com'}
  request={'request_id':'new20261125','saved_recovery':{'store':site['name'],'run_id':'20'}}
  lane='requested-new20261125-3-'+key(site)
  runs=[{'databaseId':10,'displayTitle':'Cloud group '+lane},
        {'databaseId':20,'displayTitle':'Automatic continuation of 10','status':'completed','conclusion':'failure'}]
  fetch=Mock(return_value=json.dumps({'artifacts':[{'name':'chotuapp-checkpoint','expired':False}]}))
  self.assertEqual(saved_recovery(request,[site],runs,fetch)['status'],'checkpoint_dispatched')
  sent=fetch.call_args.args
  self.assertIn('stores='+json.dumps([site]),sent)
  self.assertIn('partition_resume=true',sent)
  self.assertIn('resume_run_id=20',sent)
  runs.append({'databaseId':30,'displayTitle':'Automatic continuation of 20','status':'in_progress'})
  fetch.reset_mock()
  self.assertEqual(saved_recovery(request,[site],runs,fetch)['status'],'newer_run_retained')
  fetch.assert_not_called()

 def test_public_next_json_stream_handles_split_product_records_without_execution(self):
  from new_store_fetch import public_next_product_state
  payload='5:'+json.dumps(['$', 'Component', None, {'product':{'id':'p1','name':'Shirt','retailPrice':2000,'password':'private'},'variants':[{'id':'v1','stockOnHand':3,'stockReserved':1}]}])+'\n'
  scripts=''.join('<script>self.__next_f.push('+json.dumps([1,chunk])+')</script>' for chunk in (payload[:40],payload[40:]))
  result=public_next_product_state(scripts)
  product=next(p for p in result['hydration_products'] if p['id']=='p1')
  self.assertEqual(product['retailPrice'],2000);self.assertNotIn('password',json.dumps(result));self.assertEqual(result['product_contexts'][0]['variants'][0]['stockOnHand'],3)
