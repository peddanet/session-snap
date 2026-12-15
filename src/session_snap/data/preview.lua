-- session-snap: preview frame for videos restored paused (loaded with mpv --script=).
-- While the video waits paused, mpv shows the frame at the position given by the script
-- option session_snap_preview-percent (default 50). The first play starts at the
-- beginning; after that the script does nothing more. Videos started playing are untouched.
local done = false

mp.register_event("file-loaded", function()
    if done or not mp.get_property_bool("pause") then
        return
    end
    local percent = tonumber(mp.get_opt("session_snap_preview-percent")) or 50
    mp.commandv("seek", tostring(percent), "absolute-percent", "exact")
    mp.observe_property("pause", "bool", function(_, paused)
        if paused == false and not done then
            done = true
            mp.commandv("seek", "0", "absolute", "exact")
        end
    end)
end)
