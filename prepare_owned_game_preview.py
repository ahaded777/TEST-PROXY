"""Prepare creator-installed local avatar code and an isolated player test.

No network requests, publishing, account writes, or installed-app edits.
The generated configuration is one explicit selected-outfit snapshot.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from studio_avatar_fixture import fixture,place,_item,ROOT,SCALARS,ACCESSORIES
from xmodz_paths import diagnostics_root,project_root


def state_root():
    return diagnostics_root() if ROOT.resolve()==project_root() else ROOT/'diagnostics'

REQUIRED_STUDIO_SOURCES = (
    'LocalAvatarSource.server.luau', 'LocalAvatarPreview.client.luau',
    'LocalAvatarVisual.luau', 'LocalAvatarSelection.luau', 'LocalAvatarJoin.client.luau',
    'LocalAvatarVisualTest.server.luau', 'LocalAvatarVisualTest.client.luau', 'CLIReport.luau',
)


def missing_studio_sources(root=None):
    directory = Path(root or ROOT) / 'studio'
    return [name for name in REQUIRED_STUDIO_SOURCES if not (directory / name).is_file()]


def literal(text):
    equals='='
    while ']'+equals+']' in text:equals+='='
    return '['+equals+'['+text+']'+equals+']'


def config_from_state(state,model_root):
    identifier=state.get('activeUserId')
    if type(identifier)!=int or identifier<=0:raise ValueError('Active account required')
    model=state.get('localAvatars',{}).get(str(identifier))
    if not model:raise ValueError('Active account has no selected outfit')
    rig=model.get('playerAvatarType')
    if rig not in ('R6','R15'):raise ValueError('Selected rig is required')
    if rig=='R6':
        from r6_avatar_builder import build_r6_character
        r6_build=build_r6_character(model,model_root=model_root)
        data=fixture(r6_build['adapted_model'],'local_owned_game_preview',model_root)
        spec=r6_build['description']
    else:
        data=fixture(model,'local_owned_game_preview',model_root)
        spec=data['cases'][0]['description']
    if spec['unsupported']:raise ValueError('Selected outfit has unsupported metadata')
    saved=state.get('localAvatarSelections',{}).get(str(identifier),{})
    revision=saved.get('revision',0) if saved.get('fingerprint')==data['avatar_fingerprint'] else 0
    return {'enabled':True,'userId':identifier,'testInStudio':True,'rig':rig,
        'fingerprint':data['avatar_fingerprint'],'selectionRevision':revision,'description':spec},data


def compatibility(data, rig, model_root):
    """Describe projection coverage without asserting ownership or native render success."""
    rows=[]
    failures={}
    for issue in data['cases'][0]['description']['unsupported']:
        failures.setdefault(issue['asset_id'],[]).append(issue['reason'])
    for asset in data['source_model'].get('assets',[]):
        identifier=asset['id'];kind=asset.get('assetType',{}).get('id')
        reasons=failures.get(identifier,[])
        category=SCALARS.get(kind) or ACCESSORIES.get(kind) or 'Unknown'
        if reasons:
            status='missing_resources' if any('model evidence' in r for r in reasons) else 'unsupported'
        elif rig=='R6' and (64<=kind<=72 or data['accessory_layering'].get(identifier)):
            status='unsupported'; reasons=['Layered rendering requires a compatible R15 rig']
        elif category.endswith('Animation'):
            status='partially_supported'; reasons=['Description retained; private visual mirrors gameplay poses, not selected animation packs']
        else:
            status='requires_experience_developer_integration'
            reasons=['Engine construction, client resource loading, and attachment audits must pass in the integrated experience']
        rows.append({'asset_id':identifier,'asset_type_id':kind,'category':category,
                     'layered':64<=kind<=72 or data['accessory_layering'].get(identifier) is True,
                     'classification':status,'reasons':reasons,
                     'metadata_available':True,'cached_model_available':(Path(model_root)/f'{identifier}.rbxm').is_file(),
                     'engine_render_verified':False,'ownership_asserted':False})
    return rows


def script(parent,cls,name,source,referent):
    item,props=_item(parent,cls,referent,name)
    ET.SubElement(props,'ProtectedString',{'name':'Source'}).text=source
    if cls!='ModuleScript':ET.SubElement(props,'bool',{'name':'Disabled'}).text='false'
    return item


def prepare(output):
    missing = missing_studio_sources()
    if missing:
        raise FileNotFoundError('Optional upstream Studio sources are missing: ' + ', '.join(missing))
    state=json.loads((state_root()/'local-inventory.json').read_text())
    config,data=config_from_state(state,state_root()/'avatar-models')
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    config_source='return game:GetService("HttpService"):JSONDecode('+literal(json.dumps(config,separators=(',',':')))+')\n'
    alternative_state=copy.deepcopy(state)
    alternative_model=alternative_state['localAvatars'][str(state['activeUserId'])]
    alternative_model['assets']=[asset for asset in alternative_model.get('assets',[])
                                if asset.get('assetType',{}).get('id')!=46]
    alternative_model.setdefault('scales',{})['width']=.85 if float(alternative_model.get('scales',{}).get('width',1))!=.85 else 1
    for asset in alternative_model.get('assets',[]):
        if asset.get('assetType',{}).get('id') in (8,41) and not data['accessory_layering'].get(asset['id']):
            asset.setdefault('meta',{}).update(position=[0,.05,0],rotation=[0,15,0],scale=[1.05,1.05,1.05])
            break
    alternative,_=config_from_state(alternative_state,state_root()/'avatar-models')
    alternative_source='return game:GetService("HttpService"):JSONDecode('+literal(json.dumps(alternative,separators=(',',':')))+')\n'
    source=(ROOT/'studio/LocalAvatarSource.server.luau').read_text()
    client=(ROOT/'studio/LocalAvatarPreview.client.luau').read_text()
    visual=(ROOT/'studio/LocalAvatarVisual.luau').read_text()
    selection=(ROOT/'studio/LocalAvatarSelection.luau').read_text()
    join=(ROOT/'studio/LocalAvatarJoin.client.luau').read_text()
    package=ET.Element('roblox',{'version':'4'})
    folder,_=_item(package,'Folder','PACKAGE','LocalAvatarPreviewPackage')
    factory=script(folder,'Script','LocalAvatarSource',source,'FACTORY')
    script(factory,'ModuleScript','Config',config_source,'SERVERCONFIG')
    script(factory,'ModuleScript','Selection',selection,'SERVERSELECTION')
    preview=script(folder,'LocalScript','LocalAvatarPreview',client,'CLIENT')
    script(preview,'ModuleScript','Config',config_source,'CLIENTCONFIG')
    script(preview,'ModuleScript','Visual',visual,'VISUAL')
    script(preview,'ModuleScript','Selection',selection,'CLIENTSELECTION')
    boot=script(folder,'LocalScript','LocalAvatarJoin',join,'JOIN')
    script(boot,'ModuleScript','Config',config_source,'JOINCONFIG')
    ET.ElementTree(package).write(output/'LocalAvatarPreviewPackage.rbxmx',encoding='utf-8',xml_declaration=True)
    test=output/'LocalAvatarPlayerTest.rbxlx';place(data,test)
    root=ET.parse(test).getroot()
    storage=root.find('Item[@class="ReplicatedStorage"]')
    server=root.find('Item[@class="ServerScriptService"]')
    for old in list(server):
        if old.tag=='Item':server.remove(old)
    factory=script(server,'Script','LocalAvatarSource',source,'FACTORY')
    script(factory,'ModuleScript','Config',config_source,'SERVERCONFIG')
    script(factory,'ModuleScript','Selection',selection,'SERVERSELECTION')
    server_tester=script(server,'Script','LocalAvatarPlayerTest',(ROOT/'studio/LocalAvatarVisualTest.server.luau').read_text(),'SERVERTEST')
    script(server_tester,'ModuleScript','Config',config_source,'SERVERTESTCONFIG')
    script(server_tester,'ModuleScript','Alternative',alternative_source,'SERVERTESTALTERNATIVE')
    marker,props=_item(storage,'BoolValue','PLAYERFIXTURE','LocalAvatarPlayerTestFixture')
    ET.SubElement(props,'bool',{'name':'Value'}).text='true'
    script(storage,'ModuleScript','CLIReport',(ROOT/'studio/CLIReport.luau').read_text(),'CLIREPORT')
    starter,_=_item(root,'StarterPlayer','STARTER','StarterPlayer')
    first,_=_item(root,'ReplicatedFirst','FIRST','ReplicatedFirst')
    boot=script(first,'LocalScript','LocalAvatarJoin',join,'JOIN')
    script(boot,'ModuleScript','Config',config_source,'JOINCONFIG')
    scripts,_=_item(starter,'StarterPlayerScripts','STARTERSCRIPTS','StarterPlayerScripts')
    production=script(scripts,'LocalScript','LocalAvatarPreview',client,'PRODUCTIONCLIENT')
    script(production,'ModuleScript','Config',config_source,'PRODUCTIONCONFIG')
    script(production,'ModuleScript','Visual',visual,'PRODUCTIONVISUAL')
    script(production,'ModuleScript','Selection',selection,'PRODUCTIONSELECTION')
    tester=script(scripts,'LocalScript','LocalAvatarPlayerTest',(ROOT/'studio/LocalAvatarVisualTest.client.luau').read_text(),'CLIENTTEST')
    script(tester,'ModuleScript','Config',config_source,'CLIENTCONFIG')
    script(tester,'ModuleScript','Alternative',alternative_source,'CLIENTALTERNATIVE')
    ET.ElementTree(root).write(test,encoding='utf-8',xml_declaration=True)
    (output/'Config.luau').write_text(config_source)
    report={'scope':'owned_game_local_preview_preparation','selected_assets':len(data['source_model']['assets']),
        'accessories':len(config['description']['accessories']),'rig':config['rig'],
        'fingerprint':config['fingerprint'],'published':False,'account_writes':False,
        'automatically_follows_proxy_selection':False,'native_player_test_passed':False,
        'compatibility':compatibility(data,config['rig'],state_root()/'avatar-models')}
    (output/'preparation.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def prepare_install(output):
    output=Path(output)
    target=json.loads((output/'target-private.json').read_text())
    state=json.loads((state_root()/'local-inventory.json').read_text())
    if target['userId']!=state['activeUserId']:raise ValueError('Target belongs to a different active account')
    context='''
assert(game:GetService("RunService"):IsStudio(),"Studio required")
local target=game:GetService("HttpService"):JSONDecode(__TARGET__)
local service=game:GetService("StudioTestService")
assert(service.EditModeActive,"Stop the current test before installing")
local context={placeMatches=game.PlaceId==target.placeId,universeMatches=game.GameId==target.universeId,
 creatorMatches=game.CreatorType==Enum.CreatorType.User and game.CreatorId==target.userId,
 studioAccountMatches=game:GetService("StudioService"):GetUserId()==target.userId}
local valid=context.placeMatches and context.universeMatches and context.creatorMatches and context.studioAccountMatches
local emit=(function()
__EMITTER__
end)()
'''.replace('__TARGET__',literal(json.dumps(target))).replace('__EMITTER__',(ROOT/'studio/CLIReport.luau').read_text())
    verifier=context+'''
context.case="OwnedGameEditorAccess";context.passed=valid
emit({scope="OwnedGamePreviewAccess",complete=true,results={context},published=false,gameChanged=false,accountWrites=false})
'''
    (output/'VerifyOwnedGameCLI.luau').write_text(verifier)
    install=context+'''
assert(valid,"Wrong place, creator, universe, or signed-in Studio account")
local serverParent=game:GetService("ServerScriptService")
local clientParent=game:GetService("StarterPlayer"):FindFirstChildOfClass("StarterPlayerScripts")
assert(clientParent,"StarterPlayerScripts missing")
assert(not serverParent:FindFirstChild("LocalAvatarSource"),"An existing LocalAvatarSource must be reviewed before replacement")
assert(not clientParent:FindFirstChild("LocalAvatarPreview"),"An existing LocalAvatarPreview must be reviewed before replacement")
assert(not game:GetService("ReplicatedStorage"):FindFirstChild("LocalAvatarPreviewSource"),"An existing prefab must be reviewed before replacement")
assert(not game:GetService("ReplicatedFirst"):FindFirstChild("LocalAvatarJoin"),"An existing join script must be reviewed before replacement")
local configSource=__CONFIG__
local function module(parent,name,source)
 local item=Instance.new("ModuleScript");item.Name=name;item.Source=source;item.Parent=parent;return item
end
local server=Instance.new("Script");server.Name="LocalAvatarSource";server.Disabled=true;server.Source=__SERVER__
module(server,"Config",configSource)
module(server,"Selection",__SELECTION__)
local client=Instance.new("LocalScript");client.Name="LocalAvatarPreview";client.Disabled=true;client.Source=__CLIENT__
module(client,"Config",configSource);module(client,"Visual",__VISUAL__)
module(client,"Selection",__SELECTION__)
local join=Instance.new("LocalScript");join.Name="LocalAvatarJoin";join.Disabled=true;join.Source=__JOIN__
module(join,"Config",configSource)
server:SetAttribute("LocalAvatarPreviewPackage",1);client:SetAttribute("LocalAvatarPreviewPackage",1)
server.Parent=serverParent;client.Parent=clientParent;join.Parent=game:GetService("ReplicatedFirst")
server.Disabled=false;client.Disabled=false;join.Disabled=false
emit({scope="OwnedGamePreviewInstallation",complete=true,results={{case="InstallLocalAppearance",passed=true}},
 published=false,accountWrites=false,selectedOutfitSnapshot=true,automaticallyFollowsProxySelection=false})
'''
    replacements={'__CONFIG__':(output/'Config.luau').read_text(),
        '__SERVER__':(ROOT/'studio/LocalAvatarSource.server.luau').read_text(),
        '__CLIENT__':(ROOT/'studio/LocalAvatarPreview.client.luau').read_text(),
        '__VISUAL__':(ROOT/'studio/LocalAvatarVisual.luau').read_text(),
        '__SELECTION__':(ROOT/'studio/LocalAvatarSelection.luau').read_text()}
    replacements['__JOIN__']=(ROOT/'studio/LocalAvatarJoin.client.luau').read_text()
    for marker,text in replacements.items():install=install.replace(marker,literal(text))
    (output/'InstallLocalAvatarPreviewCLI.luau').write_text(install)
    return {'scope':'owned_game_installer_preparation','files_prepared':2,'game_changed':False,'published':False}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=state_root()/'owned-game-preview')
    parser.add_argument('--prepare-install',action='store_true',help='Prepare guarded installer and read-only editor access check')
    args=parser.parse_args();print(json.dumps(prepare_install(args.output) if args.prepare_install else prepare(args.output)))
