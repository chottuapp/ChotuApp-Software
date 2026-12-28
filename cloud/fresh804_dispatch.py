"""Explicit one-time fresh restart: save/stop prior fetches, then at most three stores per runner."""
import json,os,subprocess,time,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datetime import datetime,timezone
from group_fetch import groups
from fetch_update_release import stop_previous
from source_research import publish
ROOT=Path(__file__).resolve().parents[1];REPO='chottuapp/ChotuApp-Software'
def gh(*args):return subprocess.run(['gh',*args],capture_output=True,text=True,check=True,timeout=90).stdout

def publish_progress(report,branch='fetch-update-reports'):
 # Actions run titles are the authoritative duplicate-dispatch guard. A
 # report-branch push outage must not stop the remaining authorized lanes.
 if report.get('progress_report_unavailable'):return
 try:publish(report,branch=branch)
 except subprocess.CalledProcessError:
  report['progress_report_unavailable']=True
  print('Progress report unavailable; continuing dispatch with Actions duplicate guards.',flush=True)

def selected_sites(registry,request):
 if not 1<=len(registry)<=100 or len({row['name'] for row in registry})!=len(registry):raise ValueError('Unique approved registry stores required')
 from locked_store_rules import OWNER_PAUSED_STORES
 excluded=set(request.get('excluded_stores',[]))
 owner_paused=OWNER_PAUSED_STORES
 if request.get('khaadi_fresh_enabled') is False:excluded.add('Khaadi')
 if not excluded<={row['name'] for row in registry}:raise ValueError('Unknown excluded store')
 sites=[row for row in registry if row['name'] not in excluded|owner_paused and row.get('enabled',True) is not False]
 if not sites:raise ValueError('No stores selected for fresh fetching')
 return sites

def campaign_sites(root,request):
 registry=json.loads((root/'cloud/fetch-update-release.json').read_text())['fresh_stores']
 sites=selected_sites(registry,request)
 if request.get('include_pending_store_batch'):
  from new_store_fetch import validate
  additive=validate(json.loads((root/'cloud/pending-store-fetch-request.json').read_text()),skip_paused=True)
  if {site['name'] for site in registry}&{site['name'] for site in additive}:
   raise ValueError('Fresh and additive storefront registries overlap')
  sites.extend(additive)
 return sites

def planned_groups(sites,request):
 skipped=set(request.get('completed_stores',[]))|set(request.get('skip_fresh_stores',[]))
 solo=set(request.get('additive_solo_stores',[]))
 remaining=[site for site in sites if site['name'] not in skipped|solo]
 additive=[[site] for site in sites if site['name'] in solo-skipped]
 size=request.get('maximum_stores_per_runner')
 if size in (1,2):return [remaining[i:i+size] for i in range(0,len(remaining),size)]+additive
 return (groups(remaining) if remaining else [])+additive

def lane_prefix(request):
 base='audit804-'+request['campaign_id']+'-'
 generation=request.get('refresh_generation')
 if generation:
  import re
  if not re.fullmatch(r'refresh\d{8}-[a-f0-9]{8}',generation):raise ValueError('Invalid refresh generation')
  base+=generation+'-'
 return base+('solo-' if request.get('runner_plan')=='solo' else '')

def chain_ids(runs,roots):
 owned={str(root) for root in roots}
 for _ in runs:
  more={str(run['databaseId']) for run in runs if run.get('displayTitle','').startswith('Automatic continuation of ') and run['displayTitle'].split()[-1] in owned}
  if more<=owned:break
  owned.update(more)
 return owned

def main():
 request=json.loads((ROOT/'cloud/audit804-release.json').read_text());campaign=request['campaign_id'];prefix='Cloud group '+lane_prefix(request)
 if request.get('fetch_paused'):
  from pause_fresh_batch import pause_batch
  pause_batch(request)
  return
 sites=campaign_sites(ROOT,request)
 if request.get('priority_stores'):
  from priority_fresh_recovery import recover_priority
  recover_priority(request,sites)
  return
 if request.get('resume_pause_run_id'):
  from resume_fresh_batch import resume_batch
  resume_batch(request,sites)
  return
 if request.get('maximum_stores_per_runner') not in (1,2,3) or request.get('destination_folder')!='ChotuApp 19-10-2026 11-36AM':raise ValueError('Unexpected requested fresh policy')
 report={'run_id':os.environ['GITHUB_RUN_ID'],'campaign_id':campaign,'checked_utc':datetime.now(timezone.utc).isoformat(),'groups':[],'phone':{'store':'Khaadi','status':'cloud_fresh_attempt_requested_no_phone_required' if any(site['name']=='Khaadi' for site in sites) else 'excluded_by_owner_request','fresh_campaign_id':campaign},'stopped':[]}
 publish_progress(report)
 # Block old auto-continuation roots, including already running jobs that use old source code.
 def runs():return json.loads(gh('run','list','--repo',REPO,'--workflow','cloud-fetch.yml','--limit','100','--json','databaseId,displayTitle,status'))
 for _ in range(3):
  current=runs();owned=chain_ids(current,{str(run['databaseId']) for run in current if run.get('displayTitle','').startswith(prefix)})
  preserved=chain_ids(current,request.get('preserve_active_run_ids',[]))
  report['preserved_active_runs']=[str(run['databaseId']) for run in current if run['status']!='completed' and str(run['databaseId']) in preserved]
  active=[run for run in current if run['status']!='completed' and str(run['databaseId']) not in owned|preserved]
  if not active:break
  for run in active:
   stop_previous(str(run['databaseId']));report['stopped'].append(str(run['databaseId']));publish_progress(report)
 else:raise RuntimeError('Old fetching still active; fresh dispatch withheld')
 existing=runs()
 plan=planned_groups(sites,request)
 for index,stores in enumerate(plan,1):
  lane=lane_prefix(request)+str(index);title='Cloud group '+lane
  item={'runner_group':lane,'stores':stores,'status':'already_dispatched' if any(run['displayTitle']==title for run in existing) else 'pending'};report['groups'].append(item)
  if item['status']=='pending':
   resume=request.get('resume_sources',{}).get(stores[0]['name']) if len(stores)==1 else None
   extra=['-f','resume_run_id='+str(resume),'-f','partition_resume=true'] if resume else []
   gh('workflow','run','cloud-fetch.yml','--repo',REPO,'--ref','main','-f','stores='+json.dumps(stores,separators=(',',':')),'-f','runner_group='+lane,'-f','minutes='+str(request.get('fetch_segment_minutes',90)),'-f','save_checkpoint=true','-f','auto_continue_limit=48','-f','auto_continue_once=false',*extra)
   item['status']='dispatched'
  print('Fresh lane '+str(index)+'/'+str(len(plan))+': '+item['status'],flush=True)
 report['dispatch']='complete';report['checked_utc']=datetime.now(timezone.utc).isoformat();publish_progress(report);print('Fresh dispatch complete:',len(report['groups']),'runners, store-isolated plan; selected stores: '+str(len(sites))+'; source failures remain explicit.')
if __name__=='__main__':main()
