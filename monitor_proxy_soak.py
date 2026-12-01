"""Bounded, read-only process/log sampling. Does not claim visual correctness."""
import argparse
import json
import time
from datetime import datetime,timezone
from pathlib import Path
import psutil
from roblox_webview_processes import resolve_player_path

ROOT=Path(__file__).resolve().parent

def timestamp():return datetime.now(timezone.utc).isoformat()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--minutes',type=float,default=60)
    parser.add_argument('--interval',type=float,default=30)
    args=parser.parse_args()
    if not 0<args.minutes<=60 or not 1<=args.interval<=60:parser.error('Use 0–60 minutes and 1–60 second samples')
    output=ROOT/'diagnostics/proxy-soak-status.json'
    relay_id=int((ROOT/'session-relay.pid').read_text().strip())
    relay=psutil.Process(relay_id)
    if not any('session_currency_proxy.py' in part for part in relay.cmdline()):raise ValueError('Relay identity did not match')
    player_path=resolve_player_path()
    if player_path is None:raise ValueError('Roblox Player was not found. Install it or set XMODZ_ROBLOX_PLAYER.')
    players=[proc for proc in psutil.process_iter(['name','exe'])
             if proc.info['name']=='RobloxPlayerBeta.exe' and proc.info['exe'] and
             Path(proc.info['exe']).resolve()==player_path]
    if len(players)!=1:raise ValueError('Expected one running process for the selected Roblox Player installation')
    player=players[0];identities={relay.pid:relay.create_time(),player.pid:player.create_time()}
    started=time.monotonic();deadline=started+args.minutes*60
    report={'phase':'running','started_utc':timestamp(),'requested_minutes':args.minutes,
        'limits':['Process liveness does not prove a game connection or correct avatar rendering.',
                  'This observer performs no purchases, account writes, restarts or network edits.'],
        'samples':[]}
    while True:
        processes=[]
        for process in (relay,player):
            row={'role':'relay' if process.pid==relay.pid else 'player','pid':process.pid,'alive':False}
            try:
                row['alive']=process.is_running() and process.create_time()==identities[process.pid]
                if row['alive']:
                    row.update(rss_bytes=process.memory_info().rss,handles=process.num_handles(),threads=process.num_threads())
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
            processes.append(row)
        log=(ROOT/'session-relay.stdout.log').read_text(errors='replace')
        sample={'checked_utc':timestamp(),'elapsed_seconds':round(time.monotonic()-started,2),
            'processes':processes,'relay_errors':log.count('[RELAY ERROR]'),
            'upstream_timeouts':sum('[CONNECT ERROR]' in line and 'WinError 121' in line for line in log.splitlines()),
            'capture_errors':log.count('[GAME CAPTURE ERROR]')}
        report['samples'].append(sample)
        if not all(row['alive'] for row in processes):report['phase']='process_stopped'
        elif time.monotonic()>=deadline:report['phase']='sampling_complete'
        temp=output.with_suffix('.tmp');temp.write_text(json.dumps(report,indent=2),encoding='utf8');temp.replace(output)
        if report['phase']!='running':break
        time.sleep(min(args.interval,max(0,deadline-time.monotonic())))

if __name__=='__main__':main()
