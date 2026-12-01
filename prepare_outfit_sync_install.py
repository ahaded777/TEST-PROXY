"""Prepare a guarded upgrade of the already published owner-only visual scripts."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from owned_outfit_sync import ROOT, selection
from prepare_owned_game_preview import literal


def prepare(root=ROOT):
    root = Path(root)
    target, config = selection(root)
    config['sync'] = {'enabled':True, 'placeId':target['placeId'], 'universeId':target['universeId']}
    config_source = 'return game:GetService("HttpService"):JSONDecode(' + literal(
        json.dumps(config, separators=(',', ':'), allow_nan=False)) + ')\n'
    legacy = ET.parse(root/'diagnostics/owned-game-preview/LocalAvatarPreviewPackage.rbxmx').getroot()
    reviewed_path=root/'diagnostics/owned-game-sync/reviewed-v35-package.rbxmx'
    reviewed=ET.parse(reviewed_path).getroot() if reviewed_path.exists() else legacy
    prior_path=root/'diagnostics/owned-game-sync/join-readiness/reviewed-v40-package.rbxmx'
    prior=ET.parse(prior_path).getroot() if prior_path.exists() else reviewed
    prior_config_path=root/'diagnostics/owned-game-sync/join-readiness/reviewed-v40-config.luau'
    prior_config=prior_config_path.read_text() if prior_config_path.exists() else config_source
    def saved(name, child=None, package=legacy):
        item = next((i for i in package.findall('.//Item')
                     if i.findtext('Properties/string[@name="Name"]') == name), None)
        if item is None:
            raise ValueError('Previously reviewed package is missing a production script')
        if child:
            item = next((i for i in item.findall('Item')
                         if i.findtext('Properties/string[@name="Name"]') == child), None)
        if item is None:
            raise ValueError('Previously reviewed package is missing a production module')
        return item.findtext('Properties/ProtectedString[@name="Source"]')
    source = '''local http=game:GetService("HttpService")
local target=http:JSONDecode(__TARGET__)
assert(game:GetService("RunService"):IsStudio(),"Studio required")
assert(game:GetService("StudioTestService").EditModeActive,"Stop the test before installation")
assert(game.PlaceId==target.placeId and game.GameId==target.universeId,"Wrong experience")
assert(game.CreatorType==Enum.CreatorType.User and game.CreatorId==target.userId,"Wrong creator")
assert(game:GetService("StudioService"):GetUserId()==target.userId,"Wrong Studio account")
local server=game:GetService("ServerScriptService"):FindFirstChild("LocalAvatarSource")
local parent=game:GetService("StarterPlayer"):FindFirstChildOfClass("StarterPlayerScripts")
local client=parent and parent:FindFirstChild("LocalAvatarPreview")
assert(server and server:IsA("Script") and client and client:IsA("LocalScript"),"Reviewed installation missing")
local nextServer,nextClient,nextVisual,nextSelection,nextConfig=__SERVER__,__CLIENT__,__VISUAL__,__SELECTION__,__CONFIG__
local first=game:GetService("ReplicatedFirst")
local join=first:FindFirstChild("LocalAvatarJoin")
local nextJoin=__JOIN__
assert(not join or join:IsA("LocalScript") and join.Source==nextJoin and join.Config.Source==nextConfig,"Existing join script changed; preserved")
assert(server.Source==__OLD_SERVER__ or server.Source==__REVIEWED_SERVER__ or server.Source==__PRIOR_SERVER__ or server.Source==nextServer,"Server source changed; preserved")
assert(client.Source==__OLD_CLIENT__ or client.Source==__PRIOR_CLIENT__ or client.Source==nextClient,"Client source changed; preserved")
assert(server.Config.Source==__OLD_SERVER_CONFIG__ or server.Config.Source==__PRIOR_CONFIG__ or server.Config.Source==nextConfig,"Server config changed; preserved")
assert(client.Config.Source==__OLD_CLIENT_CONFIG__ or client.Config.Source==__PRIOR_CONFIG__ or client.Config.Source==nextConfig,"Client config changed; preserved")
assert(client.Visual.Source==__OLD_VISUAL__ or client.Visual.Source==__REVIEWED_VISUAL__ or client.Visual.Source==__PRIOR_VISUAL__ or client.Visual.Source==nextVisual,"Visual source changed; preserved")
for _,parentScript in {server,client} do
 local existing=parentScript:FindFirstChild("Selection")
 assert(not existing or existing:IsA("ModuleScript") and existing.Source==nextSelection,"Existing selection module changed; preserved")
end
local originals={server.Source,client.Source,client.Visual.Source,server.Config.Source,client.Config.Source,server.Disabled,client.Disabled}
local created={}
local ok,reason=pcall(function()
 server.Disabled=true;client.Disabled=true
 for _,parentScript in {server,client} do
  if not parentScript:FindFirstChild("Selection") then
   local module=Instance.new("ModuleScript");module.Name="Selection";module.Source=nextSelection
   module.Parent=parentScript;table.insert(created,module)
  end
 end
 server.Config.Source=nextConfig;client.Config.Source=nextConfig;client.Visual.Source=nextVisual
 server.Source=nextServer;client.Source=nextClient
 if not join then
  join=Instance.new("LocalScript");join.Name="LocalAvatarJoin";join.Disabled=true
  table.insert(created,join);join.Source=nextJoin
  local module=Instance.new("ModuleScript");module.Name="Config";module.Source=nextConfig;module.Parent=join
  join.Parent=first;join.Disabled=false
 end
 server.Disabled=originals[6];client.Disabled=originals[7]
end)
if not ok then
 server.Source=originals[1];client.Source=originals[2];client.Visual.Source=originals[3]
 server.Config.Source=originals[4];client.Config.Source=originals[5]
 server.Disabled=originals[6];client.Disabled=originals[7]
 for _,module in created do module:Destroy() end
 error(reason)
end
print("OWNED_OUTFIT_SYNC_INSTALL_RESULT "..http:JSONEncode({scope="owned_outfit_sync_install",installed=true,
 placeVersion=game.PlaceVersion,accountAvatarSaved=false,published=false}))
'''
    values = {'__TARGET__':json.dumps(target), '__CONFIG__':config_source,
        '__SERVER__':(root/'studio/LocalAvatarSource.server.luau').read_text(),
        '__CLIENT__':(root/'studio/LocalAvatarPreview.client.luau').read_text(),
        '__VISUAL__':(root/'studio/LocalAvatarVisual.luau').read_text(),
        '__SELECTION__':(root/'studio/LocalAvatarSelection.luau').read_text(),
        '__JOIN__':(root/'studio/LocalAvatarJoin.client.luau').read_text(),
        '__PRIOR_SERVER__':saved('LocalAvatarSource',package=prior),
        '__PRIOR_CLIENT__':saved('LocalAvatarPreview',package=prior),
        '__PRIOR_VISUAL__':saved('LocalAvatarPreview','Visual',package=prior),
        '__PRIOR_CONFIG__':prior_config,
        '__OLD_SERVER__':saved('LocalAvatarSource'), '__OLD_CLIENT__':saved('LocalAvatarPreview'),
        '__REVIEWED_SERVER__':saved('LocalAvatarSource',package=reviewed),
        '__REVIEWED_VISUAL__':saved('LocalAvatarPreview','Visual',package=reviewed),
        '__OLD_SERVER_CONFIG__':saved('LocalAvatarSource', 'Config'),
        '__OLD_CLIENT_CONFIG__':saved('LocalAvatarPreview', 'Config'),
        '__OLD_VISUAL__':saved('LocalAvatarPreview', 'Visual')}
    # Replace complete tokens together: inserted source is never searched again.
    import re
    source = re.sub('|'.join(re.escape(k) for k in values), lambda m:literal(values[m.group()]), source)
    output = root/'diagnostics/owned-game-sync'
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    (output/'InstallOutfitSyncCLI.luau').write_text(source, encoding='utf8')
    (output/'Config.luau').write_text(config_source, encoding='utf8')
    return {'scope':'owned_outfit_sync_preparation', 'script_count':3, 'automatic_sync':True,
            'game_changed':False, 'published':False, 'fingerprint':config['fingerprint']}


if __name__ == '__main__':
    print(json.dumps(prepare()))
