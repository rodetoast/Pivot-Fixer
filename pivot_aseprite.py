"""Headless Aseprite adapter retaining the v0.3.3 Lua geometry."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import monotonic
from uuid import uuid4

from pivot_diagnostics import event
from pivot_files import backup_source, fingerprint, publish_copy, safe_filename, staged_output


def read_result(stream):
    result = json.load(stream)
    if not isinstance(result, dict) or not isinstance(result.get("ok"), bool):
        raise ValueError("Unexpected Aseprite result")
    return result


def remove_temporary(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:
        event("ase.cleanup", "failed", code="TEMP_REMOVE")


def ase_save_target(source, suffix, *, output_dir=None, overwrite=False):
    source = Path(source).absolute()
    if overwrite:
        return source
    target = source.with_name(safe_filename(f"{source.stem}{suffix}{source.suffix}"))
    return Path(output_dir).absolute() / target.name if output_dir is not None else target


class AsepriteEngine:
    def __init__(self, exe_path, *, timeout=60):
        self.exe_path = os.fspath(exe_path) if exe_path else ""
        self.timeout = timeout

    @staticmethod
    def validate_aseprite_path(path):
        return bool(isinstance(path, (str, os.PathLike)) and path
                    and os.fspath(path).lower().endswith(".exe") and os.path.isfile(path))

    def run_aseprite_cli(self, args):
        job = uuid4().hex
        started = monotonic()

        def finish(code, ok=False, output="", exit_code=None):
            event("ase.cli", "ok" if ok else "failed", code=code, job_id=job,
                  elapsed_ms=round((monotonic() - started) * 1000), exit_code=exit_code)
            return ok, output

        if not self.validate_aseprite_path(self.exe_path):
            return finish("HOST_PATH", output="Invalid Aseprite path")
        try:
            result = subprocess.run([self.exe_path, "-b", *args], capture_output=True,
                                    text=True, errors="replace", timeout=self.timeout,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except subprocess.TimeoutExpired:
            return finish("HOST_TIMEOUT", output="Aseprite CLI timed out")
        except OSError as exc:
            return finish("HOST_LAUNCH", output=str(exc))
        if result.returncode:
            return finish("HOST_EXIT", output=result.stderr[-2000:], exit_code=result.returncode)
        return finish("HOST_OK", True, result.stdout, result.returncode)

    def create_temp_lua_script(self, content):
        fd, path = tempfile.mkstemp(suffix=".lua", text=True)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def create_aseprite_inspect_lua(self):
        content = """
local app = app
local sprite = app.activeSprite
if not sprite then return end

local function get_layers(layer, prefix, result)
    for _, l in ipairs(layer.layers) do
        local path = prefix .. l.name
        table.insert(result, {name=l.name, path=path, isGroup=l.isGroup, isVisible=l.isVisible})
        if l.isGroup then
            get_layers(l, path .. "/", result)
        end
    end
end

local layers = {}
for _, l in ipairs(sprite.layers) do
    local path = l.name
    table.insert(layers, {name=l.name, path=path, isGroup=l.isGroup, isVisible=l.isVisible})
    if l.isGroup then
        get_layers(l, path .. "/", layers)
    end
end

local tags = {}
for _, t in ipairs(sprite.tags) do
    table.insert(tags, {name=t.name, fromFrame=t.fromFrame.frameNumber, toFrame=t.toFrame.frameNumber})
end

local durations_ms = {}
for _, frame in ipairs(sprite.frames) do
    local duration = frame.duration
    table.insert(durations_ms, duration and math.floor(duration * 1000 + 0.5) or 0)
end

local data = {
    width = sprite.width,
    height = sprite.height,
    frames = #sprite.frames,
    durations_ms = durations_ms,
    layers = layers,
    tags = tags
}

local function to_json(val)
    local t = type(val)
    if t == "number" or t == "boolean" then
        return tostring(val)
    elseif t == "string" then
        return '"' .. val:gsub('"', '\\"') .. '"'
    elseif t == "table" then
        local is_dict = false
        for k, v in pairs(val) do
            if type(k) == "string" then is_dict = true break end
        end
        if is_dict then
            local items = {}
            for k, v in pairs(val) do
                table.insert(items, '"' .. k .. '":' .. to_json(v))
            end
            return "{" .. table.concat(items, ",") .. "}"
        else
            local items = {}
            for _, v in ipairs(val) do
                table.insert(items, to_json(v))
            end
            return "[" .. table.concat(items, ",") .. "]"
        end
    else
        return "null"
    end
end

local out_path = app.params["output_path"]
if out_path then
    local f = io.open(out_path, "w")
    f:write(to_json(data))
    f:close()
end
"""
        return self.create_temp_lua_script(content)

    def inspect_aseprite_file(self, path):
        if not self.validate_aseprite_path(self.exe_path): return None
        script = self.create_aseprite_inspect_lua()
        fd, out_path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            args = [path, "--script-param", f"output_path={out_path}", "--script", script]
            ok, _ = self.run_aseprite_cli(args)
            if ok and os.path.exists(out_path):
                with open(out_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    return data if isinstance(data, dict) and isinstance(data.get('layers'), list) else None
            return None
        except:
            return None
        finally:
            remove_temporary(script)
            remove_temporary(out_path)

    def export_aseprite_preview_png(self, path, frame=1):
        if not self.validate_aseprite_path(self.exe_path): return None
        import tempfile, glob
        from PIL import Image

        tmp_dir = tempfile.mkdtemp(prefix="pivot_ase_preview_")
        out_path = os.path.join(tmp_dir, "preview.png")

        candidates = []
        candidates.append(max(0, int(frame) - 1))
        candidates.append(max(0, int(frame)))

        for idx in candidates:
            # 이전 시도 파일 정리
            for old in glob.glob(os.path.join(tmp_dir, "*.png")):
                try:
                    os.remove(old)
                except:
                    pass

            args = [path, "--frame-range", f"{idx},{idx}", "--save-as", out_path]
            ok, log = self.run_aseprite_cli(args)

            pngs = glob.glob(os.path.join(tmp_dir, "*.png"))
            valid_pngs = []
            for p in pngs:
                try:
                    if os.path.exists(p) and os.path.getsize(p) > 0:
                        with Image.open(p) as tmp_img:
                            tmp_img.verify()
                        valid_pngs.append(p)
                except (OSError, ValueError):
                    pass

            if valid_pngs:
                return valid_pngs[0]

            if not ok and log == "Aseprite CLI timed out":
                break

        shutil.rmtree(tmp_dir, ignore_errors=True)
        event("ase.preview", "failed", code="NO_VALID_PREVIEW")
        return None

    def export_aseprite_preview_png_with_visible_layers(self, path, frame=1, visible_layer_paths=None):
        if visible_layer_paths is None:
            return self.export_aseprite_preview_png(path, frame)
        if not visible_layer_paths:
            event("ase.preview", "unchanged", code="NO_VISIBLE_LAYERS")
            return None
        if not self.validate_aseprite_path(self.exe_path): return None

        import tempfile, glob
        from PIL import Image

        tmp_dir = tempfile.mkdtemp(prefix="pivot_ase_preview_layers_")
        out_path = os.path.join(tmp_dir, "preview.png")

        candidates = []
        candidates.append(max(0, int(frame) - 1))
        candidates.append(max(0, int(frame)))

        for idx in candidates:
            for old in glob.glob(os.path.join(tmp_dir, "*.png")):
                try:
                    os.remove(old)
                except:
                    pass

            args = [path]
            for layer_path in visible_layer_paths:
                args += ["--layer", layer_path]
            args += ["--frame-range", f"{idx},{idx}", "--save-as", out_path]
            ok, log = self.run_aseprite_cli(args)

            pngs = glob.glob(os.path.join(tmp_dir, "*.png"))
            valid_pngs = []
            for p in pngs:
                try:
                    if os.path.exists(p) and os.path.getsize(p) > 0:
                        with Image.open(p) as tmp_img:
                            tmp_img.verify()
                        valid_pngs.append(p)
                except (OSError, ValueError):
                    pass

            if valid_pngs:
                return valid_pngs[0]

            if not ok and log == "Aseprite CLI timed out":
                break

        shutil.rmtree(tmp_dir, ignore_errors=True)
        event("ase.preview", "failed", code="NO_VALID_PREVIEW")
        return None

    def create_aseprite_pivot_analyze_lua(self):
        content = r'''
local sprite = app.activeSprite
if not sprite then return end

local function read_lines(path)
    local result = {}
    if not path or path == "" then return result end
    local file = io.open(path, "r")
    if not file then return result end
    for line in file:lines() do
        if line ~= "" then
            table.insert(result, line)
        end
    end
    file:close()
    return result
end

local function read_layer_set(path)
    local result = {}
    for _, line in ipairs(read_lines(path)) do
        result[line] = true
    end
    return result
end

local function read_frame_ranges(path)
    local result = {}
    for _, line in ipairs(read_lines(path)) do
        local start_text, finish_text = string.match(line, "^(-?%d+),(-?%d+)$")
        if start_text and finish_text then
            table.insert(result, {
                start = tonumber(start_text),
                finish = tonumber(finish_text)
            })
        end
    end
    return result
end

local function json_escape(value)
    return value
        :gsub("\\", "\\\\")
        :gsub('"', '\\"')
        :gsub("\b", "\\b")
        :gsub("\f", "\\f")
        :gsub("\n", "\\n")
        :gsub("\r", "\\r")
        :gsub("\t", "\\t")
end

local function to_json(value)
    local value_type = type(value)
    if value_type == "nil" then
        return "null"
    elseif value_type == "boolean" or value_type == "number" then
        return tostring(value)
    elseif value_type == "string" then
        return '"' .. json_escape(value) .. '"'
    elseif value_type == "table" then
        local is_array = true
        local max_index = 0
        for key, _ in pairs(value) do
            if type(key) ~= "number" or key < 1 or math.floor(key) ~= key then
                is_array = false
                break
            end
            if key > max_index then max_index = key end
        end

        local items = {}
        if is_array then
            for index = 1, max_index do
                table.insert(items, to_json(value[index]))
            end
            return "[" .. table.concat(items, ",") .. "]"
        end

        for key, item in pairs(value) do
            table.insert(items, to_json(tostring(key)) .. ":" .. to_json(item))
        end
        return "{" .. table.concat(items, ",") .. "}"
    end
    return "null"
end

local function get_layer_path(layer)
    local path = layer.name
    local parent = layer.parent
    while parent and parent ~= sprite do
        path = parent.name .. "/" .. path
        parent = parent.parent
    end
    return path
end

local target_layers = read_layer_set(app.params["layers_path"])
local frame_ranges = read_frame_ranges(app.params["ranges_path"])
local target_frame_mode = app.params["target_frame_mode"] or "all"
local offset_x = tonumber(app.params["offset_x"]) or 0
local offset_y = tonumber(app.params["offset_y"]) or 0
local fix_x = app.params["fix_x"] ~= "0"
local fix_y = app.params["fix_y"] ~= "0"

local function frame_is_target(frame_number)
    if target_frame_mode == "all" then return true end
    for _, range in ipairs(frame_ranges) do
        if frame_number >= range.start and frame_number <= range.finish then
            return true
        end
    end
    return false
end

local target_leaf_layers = {}
local function collect_target_layers(layer)
    if layer.isGroup then
        for _, child in ipairs(layer.layers) do
            collect_target_layers(child)
        end
    else
        local path = get_layer_path(layer)
        if target_layers[path] then
            table.insert(target_leaf_layers, layer)
        end
    end
end

for _, layer in ipairs(sprite.layers) do
    collect_target_layers(layer)
end

local result = {
    ok = true,
    width = sprite.width,
    height = sprite.height,
    pivot_x = math.floor(sprite.width / 2) + offset_x,
    pivot_y = math.floor(sprite.height / 2) - offset_y,
    total_frames = #sprite.frames,
    fix_x = fix_x,
    fix_y = fix_y,
    selected_frames = 0,
    analyzed_frames = 0,
    skipped_frames = {},
    per_frame = {},
    warnings = {}
}

if #target_leaf_layers == 0 then
    result.ok = false
    result.error = "대상 레이어 경로와 일치하는 drawable 레이어가 없습니다."
end

if result.ok then
    for _, frame in ipairs(sprite.frames) do
        local frame_number = frame.frameNumber
        if frame_is_target(frame_number) then
            result.selected_frames = result.selected_frames + 1
            local left = nil
            local top = nil
            local right = nil
            local bottom = nil

            for _, layer in ipairs(target_leaf_layers) do
                local cel = layer:cel(frame_number)
                if cel and cel.image and not cel.image:isEmpty() then
                    local local_bounds = cel.image:shrinkBounds()
                    if local_bounds and local_bounds.width > 0 and local_bounds.height > 0 then
                        local cel_left = cel.position.x + local_bounds.x
                        local cel_top = cel.position.y + local_bounds.y
                        local cel_right = cel_left + local_bounds.width
                        local cel_bottom = cel_top + local_bounds.height

                        left = left and math.min(left, cel_left) or cel_left
                        top = top and math.min(top, cel_top) or cel_top
                        right = right and math.max(right, cel_right) or cel_right
                        bottom = bottom and math.max(bottom, cel_bottom) or cel_bottom
                    end
                end
            end

            if left == nil then
                table.insert(result.skipped_frames, {
                    frame = frame_number,
                    reason = "대상 레이어에 표시 가능한 픽셀이 없습니다."
                })
            else
                local bbox_width = right - left
                local bbox_height = bottom - top
                local bbox_center_x = left + math.floor(bbox_width / 2)
                local bbox_bottom_y = bottom
                local raw_dx = result.pivot_x - bbox_center_x
                local raw_dy = result.pivot_y - bbox_bottom_y
                local dx = fix_x and raw_dx or 0
                local dy = fix_y and raw_dy or 0
                local moved_left = left + dx
                local moved_top = top + dy
                local moved_right = right + dx
                local moved_bottom = bottom + dy
                local clipped = (
                    moved_left < 0 or
                    moved_top < 0 or
                    moved_right > sprite.width or
                    moved_bottom > sprite.height
                )
                local frame_warnings = {}
                if clipped then
                    table.insert(frame_warnings, "이동 후 bbox가 캔버스 밖으로 나갑니다.")
                end

                table.insert(result.per_frame, {
                    frame = frame_number,
                    bbox = {
                        left = left,
                        top = top,
                        right = right,
                        bottom = bottom,
                        width = bbox_width,
                        height = bbox_height
                    },
                    bbox_center_x = bbox_center_x,
                    bbox_bottom_y = bbox_bottom_y,
                    raw_dx = raw_dx,
                    raw_dy = raw_dy,
                    dx = dx,
                    dy = dy,
                    moved_bbox = {
                        left = moved_left,
                        top = moved_top,
                        right = moved_right,
                        bottom = moved_bottom,
                        width = bbox_width,
                        height = bbox_height
                    },
                    clipped = clipped,
                    warnings = frame_warnings
                })
                result.analyzed_frames = result.analyzed_frames + 1
            end
        end
    end
end

if result.ok and result.selected_frames == 0 then
    result.ok = false
    result.error = "분석 대상 프레임이 없습니다."
elseif result.ok and result.analyzed_frames == 0 then
    result.ok = false
    result.error = "분석 가능한 bbox가 없습니다."
end

local output_path = app.params["output_path"]
if output_path and output_path ~= "" then
    local output = io.open(output_path, "w")
    if output then
        output:write(to_json(result))
        output:close()
    end
end
'''
        return self.create_temp_lua_script(content)

    def analyze_aseprite_pivot(self, path, target_layer_paths, target_frame_mode, checked_tags, offset_x=0, offset_y=0, fix_x=True, fix_y=True):
        if not self.validate_aseprite_path(self.exe_path):
            return {"ok": False, "error": "유효한 Aseprite 실행 파일 경로가 아닙니다."}
        if not path or not os.path.exists(path):
            return {"ok": False, "error": "분석할 Aseprite 파일을 찾을 수 없습니다."}
        if not target_layer_paths:
            return {"ok": False, "error": "수정 대상으로 체크된 레이어가 없습니다."}
        if target_frame_mode == "tags" and not checked_tags:
            return {"ok": False, "error": "체크된 태그 프레임 범위가 없습니다."}

        script_path = None
        output_path = None
        layers_path = None
        ranges_path = None
        try:
            script_path = self.create_aseprite_pivot_analyze_lua()

            fd, output_path = tempfile.mkstemp(suffix=".json")
            os.close(fd)
            fd, layers_path = tempfile.mkstemp(suffix=".txt", text=True)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
                for layer_path in target_layer_paths:
                    file.write(f"{layer_path}\n")
            fd, ranges_path = tempfile.mkstemp(suffix=".txt", text=True)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
                for start, finish in checked_tags:
                    file.write(f"{int(start)},{int(finish)}\n")

            args = [
                path,
                "--script-param", f"output_path={output_path}",
                "--script-param", f"layers_path={layers_path}",
                "--script-param", f"ranges_path={ranges_path}",
                "--script-param", f"target_frame_mode={target_frame_mode}",
                "--script-param", f"offset_x={int(offset_x)}",
                "--script-param", f"offset_y={int(offset_y)}",
                "--script-param", f"fix_x={1 if fix_x else 0}",
                "--script-param", f"fix_y={1 if fix_y else 0}",
                "--script", script_path
            ]
            ok, log = self.run_aseprite_cli(args)
            if not ok:
                return {"ok": False, "error": f"Aseprite 분석 Lua 실행 실패: {log}"}
            if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
                return {"ok": False, "error": "Aseprite 분석 결과 JSON이 생성되지 않았습니다."}

            try:
                with open(output_path, "r", encoding="utf-8") as file:
                    return read_result(file)
            except Exception as e:
                return {"ok": False, "error": f"분석 결과 JSON 해석 실패: {e}"}
        except Exception as e:
            return {"ok": False, "error": f"피봇 분석 중 오류가 발생했습니다: {e}"}
        finally:
            for temp_path in (script_path, output_path, layers_path, ranges_path):
                if temp_path and os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except:
                        pass

    def create_aseprite_pivot_apply_lua(self):
        content = r'''
local sprite = app.activeSprite
if not sprite then return end

local function read_lines(path)
    local result = {}
    if not path or path == "" then return result end
    local file = io.open(path, "r")
    if not file then return result end
    for line in file:lines() do
        if line ~= "" then
            table.insert(result, line)
        end
    end
    file:close()
    return result
end

local function read_layer_set(path)
    local result = {}
    for _, line in ipairs(read_lines(path)) do
        result[line] = true
    end
    return result
end

local function read_frame_ranges(path)
    local result = {}
    for _, line in ipairs(read_lines(path)) do
        local start_text, finish_text = string.match(line, "^(-?%d+),(-?%d+)$")
        if start_text and finish_text then
            table.insert(result, {
                start = tonumber(start_text),
                finish = tonumber(finish_text)
            })
        end
    end
    return result
end

local function json_escape(value)
    return value
        :gsub("\\", "\\\\")
        :gsub('"', '\\"')
        :gsub("\b", "\\b")
        :gsub("\f", "\\f")
        :gsub("\n", "\\n")
        :gsub("\r", "\\r")
        :gsub("\t", "\\t")
end

local function to_json(value)
    local value_type = type(value)
    if value_type == "nil" then
        return "null"
    elseif value_type == "boolean" or value_type == "number" then
        return tostring(value)
    elseif value_type == "string" then
        return '"' .. json_escape(value) .. '"'
    elseif value_type == "table" then
        local is_array = true
        local max_index = 0
        for key, _ in pairs(value) do
            if type(key) ~= "number" or key < 1 or math.floor(key) ~= key then
                is_array = false
                break
            end
            if key > max_index then max_index = key end
        end

        local items = {}
        if is_array then
            for index = 1, max_index do
                table.insert(items, to_json(value[index]))
            end
            return "[" .. table.concat(items, ",") .. "]"
        end

        for key, item in pairs(value) do
            table.insert(items, to_json(tostring(key)) .. ":" .. to_json(item))
        end
        return "{" .. table.concat(items, ",") .. "}"
    end
    return "null"
end

local function get_layer_path(layer)
    local path = layer.name
    local parent = layer.parent
    while parent and parent ~= sprite do
        path = parent.name .. "/" .. path
        parent = parent.parent
    end
    return path
end

local target_layers = read_layer_set(app.params["layers_path"])
local frame_ranges = read_frame_ranges(app.params["ranges_path"])
local target_frame_mode = app.params["target_frame_mode"] or "all"
local offset_x = tonumber(app.params["offset_x"]) or 0
local offset_y = tonumber(app.params["offset_y"]) or 0
local fix_x = app.params["fix_x"] ~= "0"
local fix_y = app.params["fix_y"] ~= "0"
local output_path = app.params["output_path"]

local function frame_is_target(frame_number)
    if target_frame_mode == "all" then return true end
    for _, range in ipairs(frame_ranges) do
        if frame_number >= range.start and frame_number <= range.finish then
            return true
        end
    end
    return false
end

local target_leaf_layers = {}
local function collect_target_layers(layer)
    if layer.isGroup then
        for _, child in ipairs(layer.layers) do
            collect_target_layers(child)
        end
    else
        local path = get_layer_path(layer)
        if target_layers[path] then
            table.insert(target_leaf_layers, layer)
        end
    end
end

local function write_result(result)
    local out_json = app.params["result_path"]
    if out_json and out_json ~= "" then
        local output = io.open(out_json, "w")
        if output then
            output:write(to_json(result))
            output:close()
        end
    end
end

for _, layer in ipairs(sprite.layers) do
    collect_target_layers(layer)
end

local result = {
    ok = true,
    width = sprite.width,
    height = sprite.height,
    pivot_x = math.floor(sprite.width / 2) + offset_x,
    pivot_y = math.floor(sprite.height / 2) - offset_y,
    total_frames = #sprite.frames,
    fix_x = fix_x,
    fix_y = fix_y,
    selected_frames = 0,
    processed_frames = 0,
    skipped_frames = {},
    clipped_frames = {},
    moved_cels = 0,
    per_frame = {},
    output_path = output_path
}

if not output_path or output_path == "" then
    result.ok = false
    result.error = "출력 파일 경로가 없습니다."
elseif #target_leaf_layers == 0 then
    result.ok = false
    result.error = "대상 레이어 경로와 일치하는 drawable 레이어가 없습니다."
end

local frame_moves = {}
if result.ok then
    for _, frame in ipairs(sprite.frames) do
        local frame_number = frame.frameNumber
        if frame_is_target(frame_number) then
            result.selected_frames = result.selected_frames + 1
            local left = nil
            local top = nil
            local right = nil
            local bottom = nil

            for _, layer in ipairs(target_leaf_layers) do
                local cel = layer:cel(frame_number)
                if cel and cel.image and not cel.image:isEmpty() then
                    local local_bounds = cel.image:shrinkBounds()
                    if local_bounds and local_bounds.width > 0 and local_bounds.height > 0 then
                        local cel_left = cel.position.x + local_bounds.x
                        local cel_top = cel.position.y + local_bounds.y
                        local cel_right = cel_left + local_bounds.width
                        local cel_bottom = cel_top + local_bounds.height

                        left = left and math.min(left, cel_left) or cel_left
                        top = top and math.min(top, cel_top) or cel_top
                        right = right and math.max(right, cel_right) or cel_right
                        bottom = bottom and math.max(bottom, cel_bottom) or cel_bottom
                    end
                end
            end

            if left == nil then
                table.insert(result.skipped_frames, {
                    frame = frame_number,
                    reason = "대상 레이어에 표시 가능한 픽셀이 없습니다."
                })
            else
                local bbox_width = right - left
                local bbox_height = bottom - top
                local bbox_center_x = left + math.floor(bbox_width / 2)
                local bbox_bottom_y = bottom
                local raw_dx = result.pivot_x - bbox_center_x
                local raw_dy = result.pivot_y - bbox_bottom_y
                local dx = fix_x and raw_dx or 0
                local dy = fix_y and raw_dy or 0
                local moved_left = left + dx
                local moved_top = top + dy
                local moved_right = right + dx
                local moved_bottom = bottom + dy
                local clipped = (
                    moved_left < 0 or
                    moved_top < 0 or
                    moved_right > sprite.width or
                    moved_bottom > sprite.height
                )
                local frame_result = {
                    frame = frame_number,
                    bbox = {
                        left = left,
                        top = top,
                        right = right,
                        bottom = bottom,
                        width = bbox_width,
                        height = bbox_height
                    },
                    bbox_center_x = bbox_center_x,
                    bbox_bottom_y = bbox_bottom_y,
                    raw_dx = raw_dx,
                    raw_dy = raw_dy,
                    dx = dx,
                    dy = dy,
                    moved_bbox = {
                        left = moved_left,
                        top = moved_top,
                        right = moved_right,
                        bottom = moved_bottom,
                        width = bbox_width,
                        height = bbox_height
                    },
                    clipped = clipped,
                    warnings = {}
                }
                if clipped then
                    table.insert(frame_result.warnings, "이동 후 bbox가 캔버스 밖으로 나갑니다.")
                    table.insert(result.clipped_frames, frame_number)
                end
                table.insert(result.per_frame, frame_result)
                table.insert(frame_moves, {frame = frame_number, dx = dx, dy = dy})
            end
        end
    end

    if result.selected_frames == 0 then
        result.ok = false
        result.error = "적용 대상 프레임이 없습니다."
    elseif #frame_moves == 0 then
        result.ok = false
        result.error = "적용 가능한 bbox가 없습니다."
    elseif #result.clipped_frames > 0 then
        result.ok = false
        result.clipped_blocked = true
        result.error = "클리핑이 예상되어 복사본 저장을 중단했습니다."
    end
end

if result.ok then
    local move_by_frame = {}
    for _, item in ipairs(frame_moves) do
        move_by_frame[item.frame] = item
    end

    app.transaction(function()
        for _, layer in ipairs(target_leaf_layers) do
            for _, frame in ipairs(sprite.frames) do
                local frame_number = frame.frameNumber
                local move = move_by_frame[frame_number]
                if move then
                    local cel = layer:cel(frame_number)
                    if cel then
                        cel.position = Point(cel.position.x + move.dx, cel.position.y + move.dy)
                        result.moved_cels = result.moved_cels + 1
                    end
                end
            end
        end
    end)

    result.processed_frames = #frame_moves
    sprite:saveCopyAs(output_path)
end

write_result(result)
'''
        return self.create_temp_lua_script(content)

    def run_aseprite_pivot_apply_copy(self, path, target_layer_paths, target_frame_mode, checked_tags, offset_x=0, offset_y=0, suffix="_pivot", fix_x=True, fix_y=True, *, output_dir=None, history=None):
        if not self.validate_aseprite_path(self.exe_path):
            return {"ok": False, "error": "유효한 Aseprite 실행 파일 경로가 아닙니다."}
        if not path or not os.path.exists(path):
            return {"ok": False, "error": "처리할 Aseprite 파일을 찾을 수 없습니다."}
        if not target_layer_paths:
            return {"ok": False, "error": "수정 대상으로 체크된 레이어가 없습니다."}
        if target_frame_mode == "tags" and not checked_tags:
            return {"ok": False, "error": "체크된 태그 프레임 범위가 없습니다."}

        source = Path(path).absolute()
        started = monotonic()
        try:
            target = ase_save_target(source, suffix.strip() or "_pivot", output_dir=output_dir)
            before = fingerprint(source)
            with staged_output(target) as staged:
                result = self._apply_pivot_to_stage(str(source), target_layer_paths, target_frame_mode,
                    checked_tags, offset_x, offset_y, fix_x, fix_y, str(staged))
                result.pop("output_path", None)
                if result.get("ok"):
                    if fingerprint(source) != before:
                        raise OSError("Source changed during processing")
                    snapshot = history.snapshot(staged) if history else None
                    output = publish_copy(staged, target, forbidden=source)
                    if history:
                        history.record(output, snapshot)
                        result["output_signature"] = snapshot[1]
                    result["output_path"] = str(output)
        except (OSError, ValueError) as exc:
            result = {"ok": False, "error": str(exc)}
        status = "saved" if result.get("ok") else "clipped" if result.get("clipped_blocked") else "failed"
        event("ase.pivot", status, job_id=uuid4().hex, elapsed_ms=round((monotonic() - started) * 1000))
        return result

    def _apply_pivot_to_stage(self, path, target_layer_paths, target_frame_mode, checked_tags,
                              offset_x, offset_y, fix_x, fix_y, output_path):
        script_path = None
        result_path = None
        layers_path = None
        ranges_path = None
        try:
            script_path = self.create_aseprite_pivot_apply_lua()
            fd, result_path = tempfile.mkstemp(suffix=".json")
            os.close(fd)
            fd, layers_path = tempfile.mkstemp(suffix=".txt", text=True)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
                for layer_path in target_layer_paths:
                    file.write(f"{layer_path}\n")
            fd, ranges_path = tempfile.mkstemp(suffix=".txt", text=True)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
                for start, finish in checked_tags:
                    file.write(f"{int(start)},{int(finish)}\n")

            args = [
                path,
                "--script-param", f"result_path={result_path}",
                "--script-param", f"output_path={output_path}",
                "--script-param", f"layers_path={layers_path}",
                "--script-param", f"ranges_path={ranges_path}",
                "--script-param", f"target_frame_mode={target_frame_mode}",
                "--script-param", f"offset_x={int(offset_x)}",
                "--script-param", f"offset_y={int(offset_y)}",
                "--script-param", f"fix_x={1 if fix_x else 0}",
                "--script-param", f"fix_y={1 if fix_y else 0}",
                "--script", script_path
            ]
            ok, log = self.run_aseprite_cli(args)
            if not ok:
                return {"ok": False, "error": f"Aseprite 피봇 보정 Lua 실행 실패: {log}", "output_path": output_path}
            if not os.path.exists(result_path) or os.path.getsize(result_path) == 0:
                return {"ok": False, "error": "Aseprite 피봇 보정 결과 JSON이 생성되지 않았습니다.", "output_path": output_path}

            try:
                with open(result_path, "r", encoding="utf-8") as file:
                    result = read_result(file)
            except Exception as e:
                return {"ok": False, "error": f"피봇 보정 결과 JSON 해석 실패: {e}", "output_path": output_path}

            result["output_path"] = output_path
            if result.get("ok"):
                if not os.path.exists(output_path) or os.path.getsize(output_path) <= 0:
                    result["ok"] = False
                    result["error"] = "복사본 파일이 생성되지 않았거나 비어 있습니다."
                elif self.inspect_aseprite_file(output_path) is None:
                    result["ok"] = False
                    result["error"] = "복사본 파일 검증에 실패했습니다."
            return result
        except Exception as e:
            return {"ok": False, "error": f"피봇 보정 복사본 생성 중 오류가 발생했습니다: {e}", "output_path": output_path}
        finally:
            for temp_path in (script_path, result_path, layers_path, ranges_path):
                if temp_path and os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except:
                        pass

    def run_aseprite_layer_move(self, files, dx, dy, target_layers_list, target_frames_mode,
                               tag_ranges, save_mode, suffix, *, output_dir=None, history=None):
        if not self.validate_aseprite_path(self.exe_path):
            return [{"ok": False, "error": "Aseprite 경로를 먼저 설정해주세요."}]
        if not files or not target_layers_list:
            return [{"ok": False, "error": "작업할 파일과 수정 레이어를 선택해주세요."}]
        if target_frames_mode not in ("all", "tags") or save_mode not in ("copy", "overwrite"):
            return [{"ok": False, "error": "잘못된 프레임 범위 또는 저장 방식입니다."}]
        if target_frames_mode == "tags" and not tag_ranges:
            return [{"ok": False, "error": "체크된 태그 프레임 범위가 없습니다."}]
        dx, dy = int(dx), int(dy)
        layers_str = "{" + ",".join(f'[{json.dumps(layer, ensure_ascii=False)}]=true'
                                    for layer in target_layers_list) + "}"
        frames_str = "{" + ",".join(f"{{start={int(start)}, finish={int(end)}}}"
                                    for start, end in tag_ranges) + "}"
        lua_content = f"""
local app = app
local sprite = app.activeSprite
if not sprite then return end

local dx = {dx}
local dy = {dy}
local target_frames_mode = "{target_frames_mode}"

local layer_names = {layers_str}
local tag_ranges = {frames_str}

local function is_frame_in_range(frame_num)
    if #tag_ranges == 0 then return false end
    for _, r in ipairs(tag_ranges) do
        if frame_num >= r.start and frame_num <= r.finish then
            return true
        end
    end
    return false
end

local function get_layer_path(layer)
    local path = layer.name
    local p = layer.parent
    while p and p ~= sprite do
        path = p.name .. "/" .. path
        p = p.parent
    end
    return path
end

local target_layers_mode = "selected"

local function process_layer(layer)
    if layer.isGroup then
        for _, sublayer in ipairs(layer.layers) do
            process_layer(sublayer)
        end
    else
        local path = get_layer_path(layer)
        if target_layers_mode == "all" or layer_names[path] then
            if target_frames_mode == "all" then
                for _, frame in ipairs(sprite.frames) do
                    local cel = layer:cel(frame.frameNumber)
                    if cel then
                        cel.position = Point(cel.position.x + dx, cel.position.y + dy)
                    end
                end
            elseif target_frames_mode == "tags" then
                for _, frame in ipairs(sprite.frames) do
                    if is_frame_in_range(frame.frameNumber) then
                        local cel = layer:cel(frame.frameNumber)
                        if cel then
                            cel.position = Point(cel.position.x + dx, cel.position.y + dy)
                        end
                    end
                end
            end
        end
    end
end

for _, layer in ipairs(sprite.layers) do
    process_layer(layer)
end

local out_path = app.params["output_path"]
if out_path then
    sprite:saveCopyAs(out_path)
end
"""
        try:
            script = self.create_temp_lua_script(lua_content)
        except OSError as exc:
            return [{"ok": False, "error": str(exc)}]
        try:
            return [self._move_one(path, script, save_mode, suffix, output_dir=output_dir,
                                   history=history) for path in files]
        finally:
            remove_temporary(script)

    def _move_one(self, path, script, save_mode, suffix, *, output_dir=None, history=None):
        source = Path(path).absolute()
        started = monotonic()
        backup = None
        result = {"ok": False, "source": str(source)}
        try:
            overwrite = save_mode == "overwrite"
            if overwrite and source.is_symlink():
                raise OSError("Cannot overwrite a symbolic link")
            target = ase_save_target(source, suffix, output_dir=output_dir, overwrite=overwrite)
            before = fingerprint(source)
            with staged_output(target) as staged:
                ok, log = self.run_aseprite_cli(
                    [str(source), "--script-param", f"output_path={staged}", "--script", script])
                if not ok:
                    raise ValueError(log or "Aseprite CLI failed")
                if not staged.is_file() or not staged.stat().st_size or self.inspect_aseprite_file(staged) is None:
                    raise ValueError("Aseprite output could not be verified")
                if fingerprint(source) != before:
                    raise OSError("Source changed during processing")
                snapshot = history.snapshot(staged) if history else None
                if overwrite:
                    backup = backup_source(source, "_aseprite_backup")
                    if fingerprint(source) != before:
                        raise OSError("Source changed before replacement")
                    os.replace(staged, target)
                    output = target
                else:
                    output = publish_copy(staged, target, forbidden=source)
                if history:
                    history.record(output, snapshot, backup, before if overwrite else None)
                    result["output_signature"] = snapshot[1]
                result.update(ok=True, output_path=str(output))
        except (OSError, ValueError) as exc:
            result["error"] = str(exc)
        if backup is not None:
            result["backup_path"] = str(backup)
        event("ase.move", "saved" if result["ok"] else "failed", job_id=uuid4().hex,
              elapsed_ms=round((monotonic() - started) * 1000), backup=backup is not None)
        return result
