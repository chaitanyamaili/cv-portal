-- Sets X-User-Id from the token's sub so rate-limiting can count per user.
-- Decoding without verifying is safe: jwt (priority 1450) verifies the same
-- token before rate-limiting (910) reads the header. Fails closed (401) if no
-- sub can be derived, so no request reaches rate-limiting without one. Also
-- 401s unless role == "authenticated" and is_anonymous is not true: any token
-- the Supabase project signs (anon key, anonymous sign-in) would otherwise pass.
local cjson = require "cjson.safe"

local function deny()
  return kong.response.exit(401, { message = "Unauthorized" })
end

-- Kong runs nginx with underscores_in_headers on, and $http_x_user_id (which
-- rate-limiting reads) matches any of these spellings. Clear them all.
for _, name in ipairs({ "X-User-Id", "X_User_Id", "X_User-Id", "X-User_Id" }) do
  kong.service.request.clear_header(name)
end

-- Exactly one Authorization header of the form "Bearer <token>". Anything else
-- is rejected, so this and the jwt plugin always see the same token.
local auth = kong.request.get_headers()["authorization"]
if type(auth) ~= "string" then return deny() end
local token = auth:match("^%s*[Bb]earer%s+(%S+)%s*$")
local payload = token and token:match("^[^.]+%.([^.]+)%.[^.]+$")
if not payload then return deny() end

payload = payload:gsub("-", "+"):gsub("_", "/")
payload = payload .. string.rep("=", (4 - #payload % 4) % 4)
local claims = cjson.decode(ngx.decode_base64(payload) or "")
if type(claims) ~= "table" or type(claims.sub) ~= "string" or claims.sub == "" then
  return deny()
end
if claims.role ~= "authenticated" or claims.is_anonymous == true then
  return deny()
end
kong.service.request.set_header("X-User-Id", claims.sub)
