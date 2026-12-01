"""Summarize captured head attachment coverage without account credentials."""
import json
from pathlib import Path
from read_avatar_model import read_model
from local_headshots import KINDS

root=Path(__file__).resolve().parent/'diagnostics'
state=json.loads((root/'local-inventory.json').read_text())
report=[]
for uid,model in state.get('localAvatars',{}).items():
    rows=[]
    for asset in model.get('assets',[]):
        if asset.get('assetType',{}).get('id') not in KINDS:continue
        path=root/'avatar-models'/f'{asset["id"]}.rbxm'
        row={'asset':asset['id'],'type':asset.get('assetType')}
        try:
            instances=read_model(path)
            row['attachments']=[r for r in instances if r['class'] in ('Vector3Value','CFrameValue','Attachment')]
        except (OSError,ValueError) as error:row['error']=str(error)
        rows.append(row)
    report.append({'account':uid,'assets':rows})
(root/'headshot-render/attachment-audit.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
