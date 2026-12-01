-- Client-only Robux send UI preview for Roblox Studio.
-- Place this LocalScript in StarterPlayerScripts. It never calls a RemoteEvent,
-- RemoteFunction, HttpService, or any Roblox purchase/transfer API.

local Players = game:GetService("Players")
local player = Players.LocalPlayer
local playerGui = player:WaitForChild("PlayerGui")

local balance = 1337
local recipientTotals = {}

local function formatNumber(value)
	local digits = tostring(math.floor(value))
	local grouped = digits:reverse():gsub("(%d%d%d)", "%1,"):reverse()
	return grouped:gsub("^,", "")
end

local colors = {
	ink = Color3.fromRGB(25, 27, 30),
	muted = Color3.fromRGB(99, 105, 115),
	blue = Color3.fromRGB(51, 95, 255),
	line = Color3.fromRGB(226, 228, 232),
	soft = Color3.fromRGB(246, 246, 248),
	white = Color3.fromRGB(255, 255, 255),
}

local gui = Instance.new("ScreenGui")
gui.Name = "RobuxSendTestPreview"
gui.ResetOnSpawn = false
gui.IgnoreGuiInset = true
gui.DisplayOrder = 100
gui.Parent = playerGui

local function corner(instance, radius)
	local item = Instance.new("UICorner")
	item.CornerRadius = UDim.new(0, radius)
	item.Parent = instance
end

local function label(parent, text, size, color, bold)
	local item = Instance.new("TextLabel")
	item.BackgroundTransparency = 1
	item.Text = text
	item.TextColor3 = color or colors.ink
	item.TextSize = size or 14
	item.Font = bold and Enum.Font.GothamBold or Enum.Font.Gotham
	item.TextXAlignment = Enum.TextXAlignment.Left
	item.TextYAlignment = Enum.TextYAlignment.Center
	item.Parent = parent
	return item
end

local function button(parent, text, color, textColor)
	local item = Instance.new("TextButton")
	item.AutoButtonColor = true
	item.BackgroundColor3 = color
	item.BorderSizePixel = 0
	item.Text = text
	item.TextColor3 = textColor or colors.ink
	item.TextSize = 14
	item.Font = Enum.Font.GothamBold
	item.Parent = parent
	corner(item, 8)
	return item
end

local page = Instance.new("Frame")
page.Name = "PreviewPage"
page.Size = UDim2.fromScale(1, 1)
page.BackgroundColor3 = colors.white
page.BorderSizePixel = 0
page.Parent = gui

local testBanner = Instance.new("TextLabel")
testBanner.Name = "TestOnlyNotice"
testBanner.Size = UDim2.new(1, 0, 0, 26)
testBanner.BackgroundColor3 = Color3.fromRGB(255, 243, 205)
testBanner.BorderSizePixel = 0
testBanner.Text = "LOCAL TEST PREVIEW  •  Send actions stay on this screen"
testBanner.TextColor3 = Color3.fromRGB(105, 75, 0)
testBanner.TextSize = 12
testBanner.Font = Enum.Font.GothamBold
testBanner.Parent = page

local header = Instance.new("Frame")
header.Position = UDim2.fromOffset(0, 26)
header.Size = UDim2.new(1, 0, 0, 64)
header.BackgroundColor3 = Color3.fromRGB(242, 243, 245)
header.BorderSizePixel = 0
header.Parent = page

local balanceTitle = label(header, "Balance: " .. formatNumber(balance) .. " Robux", 18, colors.ink, true)
balanceTitle.AnchorPoint = Vector2.new(0.5, 0.5)
balanceTitle.Position = UDim2.new(0.5, 0, 0.5, 0)
balanceTitle.Size = UDim2.new(0.5, 0, 1, 0)
balanceTitle.TextXAlignment = Enum.TextXAlignment.Center

local sendPill = Instance.new("Frame")
sendPill.AnchorPoint = Vector2.new(1, 0.5)
sendPill.Position = UDim2.new(1, -36, 0.5, 0)
sendPill.Size = UDim2.fromOffset(174, 46)
sendPill.BackgroundColor3 = colors.white
sendPill.BorderSizePixel = 0
sendPill.Parent = header
corner(sendPill, 24)

local pillBalance = label(sendPill, "R$  " .. formatNumber(balance), 17, colors.ink, true)
pillBalance.Position = UDim2.fromOffset(14, 0)
pillBalance.Size = UDim2.new(1, -91, 1, 0)

local openSend = button(sendPill, "↑  Send", Color3.fromRGB(226, 228, 232), colors.ink)
openSend.Position = UDim2.new(1, -78, 0, 6)
openSend.Size = UDim2.fromOffset(68, 34)

local content = Instance.new("Frame")
content.AnchorPoint = Vector2.new(0.5, 0)
content.Position = UDim2.new(0.5, 0, 0, 120)
content.Size = UDim2.new(0.82, 0, 1, -140)
content.BackgroundTransparency = 1
content.Parent = page

local hero = label(content, "Enjoy up to 25%\nmore Robux", 48, colors.ink, true)
hero.Position = UDim2.fromOffset(0, 12)
hero.Size = UDim2.new(1, 0, 0, 112)
hero.TextWrapped = true
hero.TextXAlignment = Enum.TextXAlignment.Center

local packageTitle = label(content, "Robux packages", 25, colors.ink, true)
packageTitle.Position = UDim2.fromOffset(0, 154)
packageTitle.Size = UDim2.new(1, 0, 0, 36)

local packageList = Instance.new("Frame")
packageList.Position = UDim2.fromOffset(0, 200)
packageList.Size = UDim2.new(1, 0, 0, 424)
packageList.BackgroundColor3 = colors.soft
packageList.BorderSizePixel = 0
packageList.Parent = content
corner(packageList, 16)

local listPadding = Instance.new("UIPadding")
listPadding.PaddingTop = UDim.new(0, 10)
listPadding.PaddingBottom = UDim.new(0, 10)
listPadding.PaddingLeft = UDim.new(0, 18)
listPadding.PaddingRight = UDim.new(0, 18)
listPadding.Parent = packageList

local listLayout = Instance.new("UIListLayout")
listLayout.Padding = UDim.new(0, 3)
listLayout.SortOrder = Enum.SortOrder.LayoutOrder
listLayout.Parent = packageList

local packs = {
	{24000, "22,500", "+ 1,500 more", "$199.99"},
	{11000, "10,000", "+ 1,000 more", "$99.99"},
	{5250, "4,500", "+ 750 more", "$49.99"},
	{3625, "3,150", "+ 475 more", "$34.99"},
	{2000, "1,700", "+ 300 more", "$19.99"},
	{1500, "1,200", "+ 300 more", "$14.99"},
	{1000, "800", "+ 200 more", "$9.99"},
	{500, "400", "+ 100 more", "$4.99"},
}

for index, pack in ipairs(packs) do
	local row = Instance.new("Frame")
	row.Name = "Package" .. index
	row.LayoutOrder = index
	row.Size = UDim2.new(1, 0, 0, 48)
	row.BackgroundTransparency = 1
	row.Parent = packageList

	local info = label(row, "R$  " .. formatNumber(pack[1]) .. "     " .. pack[2] .. "     " .. pack[3], 16, colors.ink, true)
	info.Size = UDim2.new(1, -154, 1, 0)
	info.TextTruncate = Enum.TextTruncate.AtEnd

	local price = button(row, pack[4], index == #packs and colors.blue or Color3.fromRGB(222, 223, 229), index == #packs and colors.white or colors.ink)
	price.AnchorPoint = Vector2.new(1, 0.5)
	price.Position = UDim2.new(1, 0, 0.5, 0)
	price.Size = UDim2.fromOffset(140, 40)
	price.Active = false
	price.AutoButtonColor = false
end

local shade = Instance.new("Frame")
shade.Name = "SendDialogShade"
shade.Size = UDim2.fromScale(1, 1)
shade.BackgroundColor3 = Color3.fromRGB(0, 0, 0)
shade.BackgroundTransparency = 0.42
shade.Visible = false
shade.ZIndex = 10
shade.Parent = page

local dialog = Instance.new("Frame")
dialog.AnchorPoint = Vector2.new(0.5, 0.5)
dialog.Position = UDim2.fromScale(0.5, 0.5)
dialog.Size = UDim2.new(0, 456, 0, 362)
dialog.BackgroundColor3 = Color3.fromRGB(247, 247, 248)
dialog.BorderSizePixel = 0
dialog.ZIndex = 11
dialog.Parent = shade
corner(dialog, 16)

local dialogScale = Instance.new("UIScale")
dialogScale.Scale = 1
dialogScale.Parent = dialog

local dialogTitle = label(dialog, "R$  Send Robux", 20, colors.ink, true)
dialogTitle.Position = UDim2.fromOffset(20, 14)
dialogTitle.Size = UDim2.new(1, -64, 0, 34)
dialogTitle.ZIndex = 12

local close = button(dialog, "×", dialog.BackgroundColor3, colors.ink)
close.Position = UDim2.new(1, -44, 0, 10)
close.Size = UDim2.fromOffset(30, 30)
close.TextSize = 24
close.ZIndex = 12

local disclosure = label(dialog, "Simulation only. This does not contact Roblox or send real Robux.", 12, colors.muted, false)
disclosure.Position = UDim2.fromOffset(20, 50)
disclosure.Size = UDim2.new(1, -40, 0, 32)
disclosure.ZIndex = 12

local recipientLabel = label(dialog, "Recipient username", 13, colors.ink, true)
recipientLabel.Position = UDim2.fromOffset(20, 91)
recipientLabel.Size = UDim2.new(1, -40, 0, 20)
recipientLabel.ZIndex = 12

local recipientInput = Instance.new("TextBox")
recipientInput.Position = UDim2.fromOffset(20, 118)
recipientInput.Size = UDim2.new(1, -40, 0, 42)
recipientInput.BackgroundColor3 = colors.white
recipientInput.BorderColor3 = Color3.fromRGB(207, 210, 218)
recipientInput.PlaceholderText = "Username"
recipientInput.Text = ""
recipientInput.ClearTextOnFocus = false
recipientInput.TextColor3 = colors.ink
recipientInput.PlaceholderColor3 = colors.muted
recipientInput.TextSize = 14
recipientInput.Font = Enum.Font.Gotham
recipientInput.ZIndex = 12
recipientInput.Parent = dialog
corner(recipientInput, 8)

local amountLabel = label(dialog, "Amount", 13, colors.ink, true)
amountLabel.Position = UDim2.fromOffset(20, 174)
amountLabel.Size = UDim2.new(1, -40, 0, 20)
amountLabel.ZIndex = 12

local amountInput = Instance.new("TextBox")
amountInput.Position = UDim2.fromOffset(20, 201)
amountInput.Size = UDim2.new(1, -40, 0, 42)
amountInput.BackgroundColor3 = colors.white
amountInput.BorderColor3 = Color3.fromRGB(207, 210, 218)
amountInput.Text = "100"
amountInput.ClearTextOnFocus = false
amountInput.TextColor3 = colors.ink
amountInput.TextSize = 14
amountInput.Font = Enum.Font.Gotham
amountInput.ZIndex = 12
amountInput.Parent = dialog
corner(amountInput, 8)

local result = label(dialog, "", 12, colors.muted, false)
result.Position = UDim2.fromOffset(20, 252)
result.Size = UDim2.new(1, -40, 0, 24)
result.ZIndex = 12

local cancel = button(dialog, "Cancel", Color3.fromRGB(229, 230, 233), colors.ink)
cancel.Position = UDim2.new(1, -164, 1, -60)
cancel.Size = UDim2.fromOffset(78, 40)
cancel.ZIndex = 12

local send = button(dialog, "Send", colors.blue, colors.white)
send.Position = UDim2.new(1, -78, 1, -60)
send.Size = UDim2.fromOffset(58, 40)
send.ZIndex = 12

local function closeDialog()
	shade.Visible = false
end

openSend.Activated:Connect(function()
	result.Text = ""
	shade.Visible = true
end)

close.Activated:Connect(closeDialog)
cancel.Activated:Connect(closeDialog)

send.Activated:Connect(function()
	local recipient = recipientInput.Text:gsub("^%s*(.-)%s*$", "%1")
	local amount = tonumber(amountInput.Text)
	if recipient == "" then
		result.TextColor3 = Color3.fromRGB(180, 45, 45)
		result.Text = "Enter a username for this preview."
		return
	end
	if not amount or amount % 1 ~= 0 or amount < 1 then
		result.TextColor3 = Color3.fromRGB(180, 45, 45)
		result.Text = "Enter a positive whole number."
		return
	end
	if amount > balance then
		result.TextColor3 = Color3.fromRGB(180, 45, 45)
		result.Text = "Not enough preview balance."
		return
	end

	balance -= amount
	local key = string.lower(recipient)
	recipientTotals[key] = (recipientTotals[key] or 0) + amount
	balanceTitle.Text = "Balance: " .. formatNumber(balance) .. " Robux"
	pillBalance.Text = "R$  " .. formatNumber(balance)
	result.TextColor3 = Color3.fromRGB(35, 125, 75)
	result.Text = "Simulation complete: " .. recipient .. " has " .. formatNumber(recipientTotals[key]) .. " test Robux."
end)

local function fitDialog()
	local camera = workspace.CurrentCamera
	if not camera then
		return
	end
	local width = camera.ViewportSize.X
	local height = camera.ViewportSize.Y
	dialogScale.Scale = math.min(1, (width - 32) / 456, (height - 32) / 362)
end

fitDialog()
workspace:GetPropertyChangedSignal("CurrentCamera"):Connect(fitDialog)
if workspace.CurrentCamera then
	workspace.CurrentCamera:GetPropertyChangedSignal("ViewportSize"):Connect(fitDialog)
end
