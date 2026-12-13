-- Squirrel / Wanxiang standard full pinyin. One local lattice path plus native candidates.
local wx = require("wanxiang/wanxiang")
local M = {marks = {}}
-- Only the two filters in the same context share the current menu's annotations.
-- No Candidate userdata or commit history is kept in this table.
local menus, serial = {}, 0
local tones = {}
for vowel, forms in pairs({a="āáǎà", e="ēéěè", i="īíǐì", o="ōóǒò", u="ūúǔù", v="üǖǘǚǜ"}) do
    for ch in forms:gmatch(utf8.charpattern) do tones[ch] = vowel end
end

local function load_module()
    local path = rime_api.get_user_data_dir() .. "/lua/suzu/suzu_full.so"
    local loader = package.loadlib(path, "luaopen_suzu_full")
    if loader then return loader() end
end

local function clear(env)
    env.history, env.last = "", 0
    if env.session then menus[env.session] = nil end
end

local function history(env)
    local elapsed = os.time() - env.last
    if elapsed < 0 or elapsed > 10 then clear(env) end
    return env.history
end

local function commit(ctx, env)
    menus[env.session] = nil
    if not ctx:get_option("suzu") or ctx:get_option("ascii_mode") then return clear(env) end
    local text = ctx:get_commit_text()
    if not text or text == "" or #text > 288 or not utf8.len(text) then return clear(env) end
    for _, cp in utf8.codes(text) do
        if cp < 0x3400 or cp > 0x9fff then return clear(env) end
    end
    -- Only three-byte Han characters are admitted, at most 24 in this session.
    env.history, env.last = (history(env) .. text):sub(-72), os.time()
    env.module.prepare(env.history)
end

function M.init(env)
    clear(env)
    if wx.get_input_method_type(env) ~= "pinyin" then return end
    local ok, mod = pcall(load_module)
    if not ok or not mod then
        log.warning("Suzu unavailable, keeping Wanxiang order")
        return
    end
    env.module = mod
    local config, ctx = env.engine.schema.config, env.engine.context
    serial = serial + 1
    env.session = tostring(serial)
    ctx:set_property("_suzu_session", env.session)
    env.alpha = config:get_double("suzu/alpha") or 0.35
    env.gate = config:get_double("suzu/gate") or 1.5
    env.commit = ctx.commit_notifier:connect(function(c) commit(c, env) end)
    env.update = ctx.update_notifier:connect(function(c)
        local menu = menus[env.session]
        if menu and menu.raw ~= c.input then menus[env.session] = nil end
    end)
    env.option = ctx.option_update_notifier:connect(function(c, name)
        if name == "suzu" or name == "ascii_mode" then clear(env) end
        -- Rime applies switch resets after creating filters in a new session.
        if name == "suzu" and c:get_option(name) then mod.prepare("") end
    end)
    if ctx.unhandled_key_notifier then
        env.key = ctx.unhandled_key_notifier:connect(function(_, key)
            if not key:release() then clear(env) end
        end)
    end
    if ctx:get_option("suzu") then mod.prepare("") end
end

function M.fini(env)
    for _, name in ipairs({"commit","option","key","update"}) do
        if env[name] then env[name]:disconnect(); env[name] = nil end
    end
    clear(env)
    env.module = nil
end

local eligible = {phrase=true, user_phrase=true, sentence=true}
local function matches(cand, raw, code)
    if not eligible[cand.type] or cand.start ~= 0 or cand._end ~= #raw then return false end
    -- Wanxiang supplies the full, toned reading before super_comment_preedit.
    -- Reject abbreviated, completed and corrected spellings.
    local reading = cand.comment:gsub(utf8.charpattern, tones):gsub(" ", "")
    return reading == code
end

function M.func(input, env)
    local ctx = env.engine.context
    local raw = ctx.input
    if env.session then menus[env.session] = nil end
    local enabled = env.module and ctx:get_option("suzu") and not ctx:get_option("ascii_mode")
    if enabled and raw:match("^[a-z]$") then env.module.prepare("") end
    if not enabled
        or #raw < 2 or #raw > 96 or ctx.caret_pos ~= #raw or not raw:match("^[a-z']+$")
        or wx.is_special_mode(ctx) then
        for cand in input:iter() do yield(cand) end
        return
    end
    local prefix = history(env)
    local code = raw:gsub("'", "")
    local candidates, words = {}, {}
    local iter, state, prev = input:iter()
    local next_cand
    for i = 1, 12 do
        next_cand = iter(state, prev)
        prev = next_cand
        if not next_cand or not matches(next_cand, raw, code) then break end
        local text = next_cand.text
        if #text > 36 or (#prefix < 6 and #text < 12) or (i > 1 and #text ~= #words[1]) then break end
        candidates[i], words[i] = next_cand, text
        next_cand = nil
    end
    local order, extra
    if #words > 1 or (#words == 1 and #words[1] >= 12) then
        local gate = env.gate
        if #words[1] == 3 or candidates[1].type == "user_phrase" then gate = math.max(gate, 2.5) end
        order, extra = env.module.rank(prefix, words, raw, env.alpha, gate)
    end
    if order then
        if extra then
            local sentence = Candidate("suzu_sentence", 0, #raw, extra, "")
            sentence.preedit, sentence.quality = candidates[1].preedit, candidates[1].quality
            candidates[#candidates + 1] = sentence
        end
        local menu = {raw = raw, marks = {}}
        for pos, index in ipairs(order) do
            local text = candidates[index].text
            menu.marks[text] = menu.marks[text] or
                (index > #words and "✦" or (index ~= pos and "◆" or "◇"))
        end
        menus[env.session] = menu
    end
    for i = 1, #candidates do yield(candidates[order and order[i] or i]) end
    if next_cand then yield(next_cand) end
    if prev then
        for cand in iter, state, prev do yield(cand) end
    end
end

-- Wanxiang rewrites comments and applies user pins between the two filters.
-- Annotate the displayed candidate only, keeping the original available for learning.
function M.marks.func(input, env)
    local ctx = env.engine.context
    local session = ctx:get_property("_suzu_session")
    local raw = ctx.input
    for cand in input:iter() do
        local menu = menus[session]
        local mark
        if menu and menu.raw == raw and cand.start == 0 and cand._end == #raw then
            mark = menu.marks[cand:get_genuine().text]
        end
        if mark then
            local note = cand.comment or ""
            yield(ShadowCandidate(cand, cand.type, cand.text, mark .. (note ~= "" and " " .. note or ""), false))
        else
            yield(cand)
        end
    end
end

return M
