local cjson = require "cjson.safe"
kong.service.request.clear_header("X-User-Id")
local auth = kong.request.get_header("authorization")
local token = auth and auth:match("^[Bb]earer%s+(%S+)$")
local payload = token and token:match("^[^.]+%.([^.]+)%.[^.]+$")
if not payload then return end
payload = payload:gsub("-", "+"):gsub("_", "/")
payload = payload .. string.rep("=", (4 - #payload % 4) % 4)
local claims = cjson.decode(ngx.decode_base64(payload) or "")
if type(claims) == "table" and type(claims.sub) == "string" then
  kong.service.request.set_header("X-User-Id", claims.sub)
end
