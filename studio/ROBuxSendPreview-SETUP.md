# Robux Send UI preview in Roblox Studio

This is a client-only visual demo. It does not call Roblox transfer, purchase, remote, or HTTP APIs. The balance and recipient totals exist only in the running client and reset when the play session ends.

## Add it to a Studio test place

1. Open the place in Roblox Studio.
2. In Explorer, find `StarterPlayer > StarterPlayerScripts`.
3. Insert a `LocalScript` and name it `RobuxSendPreview`.
4. Copy the contents of `RobuxSendPreview.client.lua` into that script.
5. Press **Play**. The preview appears on the client; click **Send** to open the test dialog.

Keep the **LOCAL TEST PREVIEW** banner visible when sharing the screen so viewers know the balances are simulated.
