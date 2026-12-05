-- Rebinds the local player's camera when R6LiveAvatar replaces Player.Character.
local Players = game:GetService("Players")
local player = Players.LocalPlayer

local function attachCamera(character)
	local humanoid = character:WaitForChild("Humanoid", 5)
	if not humanoid then
		return
	end
	local camera = workspace.CurrentCamera
	if camera then
		camera.CameraType = Enum.CameraType.Custom
		camera.CameraSubject = humanoid
	end
end

player.CharacterAdded:Connect(attachCamera)
if player.Character then
	attachCamera(player.Character)
end
