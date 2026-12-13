-- lua test_offline.lua /absolute/path/to/suzu_full.so [invalid|cold|badlex]
local load = assert(package.loadlib(arg[1], "luaopen_suzu_full"))
local mod = assert(load())
assert(mod == load())
mod.prepare("")
if arg[2] == "cold" then return end
local start = os.clock()
local ready
repeat
    ready = mod.prepare("")
until ready or os.clock() - start > 0.5
local words = {"经历", "经理", "精力"}
local function rank(ctx, list)
    return mod.rank(ctx, list or words, "jingli", 0.35, 1.5)
end
if arg[2] == "invalid" then
    assert(not ready and not rank("项目"))
    return
end
assert(ready)
assert(not rank(""))
assert(not rank("单"))
assert(not rank("项目", {"经理"}))
assert(not rank("项目", {"经理", "经理人"}))
assert(not rank("项目", {"English", "abc"}))
assert(not rank("项目", {"经理", "㐀㐀"}))
assert(not rank(string.rep("甲", 25)))
local order = assert(rank("项目"))
assert(order[1] == 2 and #order == #words)
local seen = {}
for _, i in ipairs(order) do
    assert(words[i] and not seen[i])
    seen[i] = true
end

-- The model is ready before the dictionary. Exercise the independent loading paths.
local function sentence(raw, base)
    return mod.rank("", {base}, raw, 0.35, 1.5)
end
assert(not sentence("bzss", "保证实施"))
assert(not sentence("baozhengshish", "保证实施"))
assert(not sentence("baozhengshishi'", "保证实施"))
assert(not sentence("baozheng''shishi", "保证实施"))
assert(not sentence("bao'zhe'ngshishi", "保证实施"))
assert(not sentence("baozhengshishi!", "保证实施"))
assert(not sentence("xiangmujingli", "项目"))
assert(not sentence("baozhengshishi", string.rep("甲", 13)))
-- Allow slow CI hosts to retry after a 22 ms fallback. Production never waits or retries.
local function infer(code, base)
    for i = 1, 60 do
        local ids, text = sentence(code, base)
        if ids then return ids, text end
        if i % 10 == 0 then os.execute("sleep 0.5") end
    end
end
local ids, text = infer("bao'zheng'shi'shi", "保证实施")
if arg[2] == "badlex" then
    assert(not ids and not text and rank("项目"))
    return
end
assert(ids and ids[1] == 2 and ids[2] == 1 and text == "保证实时")
assert(not sentence("bzss", "保证实施"))
assert(not sentence("baozhengshish", "保证实施"))
assert(not sentence("b'aozhengshishi", "保证实施"))
ids, text = infer("keguanshishi", "客观事实")
assert(ids and ids[1] == 1 and #ids == 1 and not text)
ids, text = infer("meitianlianxiyigexiaoshi", "每天联系一个小时")
assert(ids and ids[1] == 2 and text == "每天练习一个小时")
