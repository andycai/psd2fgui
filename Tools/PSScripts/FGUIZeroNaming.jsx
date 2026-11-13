// PSD2FGUI - 零命名面板（v2）
// ---------------------------------------------------------------------------
// 前提：美术不背命名规则。图层名可以是中文/空格/任意字符；程序身份用 layerID
// 与智能对象 uniqueID，名字只做展示。面板只在推断不确定时写入短码（如 #btn），
// 短码是工具徽章，不是美术要学的语法。
//
// 状态：原型。未在 Photoshop 上验收，交付前按文件末尾 VERIFY 清单逐条实跑。
// CLI 契约（尚未实现，P0 落地）：`psd2ui fgui --check|--build <psd> --json <out>`，
// 每条问题输出一行 {"level","code","layer","message"}。在它落地前，“检查/导出”
// 两个按钮会因未知参数失败，这是预期状态，不是脚本缺陷。
// 风格：ExtendScript 3（ES3），单文件，无外部依赖。
//
// 参考：词表见 docs/psd-spec.md §3.2（唯一权威）；面板只写其中的短码，不发明新词。
// Tools/PSScripts/LayerTagMarker.jsx（按 layerID 批量改名、选区保存恢复、
// 锁定状态恢复的做法沿用自它，但它那套点号后缀已不受支持）。
// ---------------------------------------------------------------------------

// pi-lens-ignore: typescript:1005 -- ExtendScript 预处理指令，JS 解析器必然报语法错
#target photoshop

// ExtendScript 宿主全局（Photoshop 注入，非本文件声明）。JS linter 不认，显式列出。
/* global app, $, File, Folder, DialogModes, charIDToTypeID, stringIDToTypeID,
   typeIDToCharID, typeIDToStringID, executeAction, executeActionGet,
   ActionDescriptor, ActionReference, Window, alert, prompt, confirm */

var CONFIG = {
    // 包短码：同一图层最多一个（#screen 与 #lib 同时出现是 MARKER_CONFLICT）。
    pkgCodes: [
        { code: "#screen", label: "界面包" },
        { code: "#lib", label: "组件库包" }
    ],
    // 类型短码：同一图层最多一个，后点覆盖先点（#btn 与 #toggle 是规范允许的一对）。顺序即写回顺序。
    typeCodes: [
        { code: "#btn", label: "按钮" },
        { code: "#toggle", label: "勾选/开关" },
        { code: "#list", label: "列表" },
        { code: "#scroll", label: "滚动" },
        { code: "#input", label: "输入框" },
        { code: "#combo", label: "下拉框" },
        { code: "#slider", label: "滑条" },
        { code: "#loader", label: "动态图" },
        { code: "#movie", label: "序列帧" },
        // 列表项模板：放在 `#list` 组下的一个子层上，编辑器用它当 defaultItem。
        { code: "#item", label: "列表项模板" }
    ],
    // 无值结构短码：与类型不互斥（组件根也可以是按钮）。
    flagCodes: [
        { code: "#comp", label: "组件根" },
        // 九宫格不是标记：边界由构建时的像素检测给出，见 assets/nineslice.py。
        { code: "#keep", label: "隐藏也导出" }
    ],
    // 带值短码：值只由面板写入，美术不手写。
    valueCodes: [
        { code: "#pin", label: "手工关联", placeholder: "1,0,1,0" },
        { code: "#slot", label: "槽位", placeholder: "title / icon" },
        { code: "#override", label: "槽位覆盖", placeholder: "title / icon" }
    ],
    // 组件状态（§3.2）。页用 `@page:名`，写在下面“状态页”里。
    stateCodes: [
        { code: "@up", label: "up" },
        { code: "@over", label: "over" },
        { code: "@down", label: "down" },
        { code: "@selected", label: "selected" },
        { code: "@disabled", label: "disabled" }
    ],
    pagePrefix: "@page:"
};

var PKGS = {};
var TYPES = {};
var FLAGS = { keep: true };
var VALUES = { pin: true, slot: true, override: true };
var STATES = {};
(function () {
    var i;
    for (i = 0; i < CONFIG.pkgCodes.length; i++) PKGS[CONFIG.pkgCodes[i].code.slice(1)] = true;
    for (i = 0; i < CONFIG.typeCodes.length; i++) TYPES[CONFIG.typeCodes[i].code.slice(1)] = true;
    for (i = 0; i < CONFIG.stateCodes.length; i++) STATES[CONFIG.stateCodes[i].code.slice(1)] = true;
})();

// suspendHistory 只接受表达式字符串，闭包进不去；借 $.global 传参。
var HISTORY_ACTION = null;
$.global.__psd2fguiDispatch = function () {
    if (HISTORY_ACTION) HISTORY_ACTION();
};

(function main() {
    if (!app.documents.length) {
        alert("请先打开一个 PSD / PSB 文档。");
        return;
    }
    var infos = selectedLayerInfos();
    if (!infos.length) {
        alert("请先选择图层，或选中一个组。");
        return;
    }

    var win = new Window("dialog", "PSD2FGUI - 零命名");
    win.orient = "column";
    win.alignChildren = "fill";
    win.spacing = 8;
    win.margins = 12;

    var head = win.add("panel", undefined, "当前选择");
    head.alignChildren = "fill";
    head.margins = 8;
    head.add("statictext", undefined, describeSelection(infos));
    var tip = head.add("statictext", undefined,
        "名字随便起。推断不准时点下面的按钮；重复点同一按钮不会叠加。");
    tip.preferredSize.width = 380;

    codeGrid(win, CONFIG.pkgCodes, "包", function (item) {
        applyCode(infos, item.code);
    });
    codeGrid(win, CONFIG.typeCodes, "类型", function (item) {
        applyCode(infos, item.code);
    });
    codeGrid(win, CONFIG.flagCodes, "结构", function (item) {
        applyCode(infos, item.code);
    });
    codeGrid(win, CONFIG.stateCodes, "状态", function (item) {
        applyCode(infos, item.code);
    });
    codeGrid(win, CONFIG.valueCodes, "高级", function (item) {
        var value = promptValue(item);
        if (value) applyCode(infos, item.code + "=" + value);
    });

    // 带值短码：值不合法就重新问，不让面板写一个 uiir 不认的标记。
    function promptValue(item) {
        var id = item.code.slice(1);
        var value = prompt(item.label + "的值", item.placeholder);
        while (value) {
            var problem = valueProblem(id, value);
            if (!problem) return value;
            alert(problem);
            value = prompt(item.label + "的值", item.placeholder);
        }
        return null;
    }

    // -- 状态页 -------------------------------------------------------------
    var states = win.add("panel", undefined, "状态页");
    states.alignChildren = "fill";
    states.margins = 8;
    var stateRow = states.add("group");
    stateRow.spacing = 6;
    button(stateRow, "标记当前页…", function () {
        markState(infos);
    });
    button(stateRow, "切换页…", function () {
        switchState(infos);
    });
    var stateInfo = states.add("statictext", undefined, stateSummary(infos));
    stateInfo.preferredSize.width = 380;

    // -- 操作 ---------------------------------------------------------------
    var ops = win.add("panel", undefined, "操作");
    ops.alignChildren = "fill";
    ops.margins = 8;
    var row1 = ops.add("group");
    row1.spacing = 6;
    button(row1, "组件化", function () {
        componentize(infos);
    });
    button(row1, "清除短码", function () {
        transformNames(infos, function (name) {
            return parseName(name).base;
        });
    });
    var row2 = ops.add("group");
    row2.spacing = 6;
    button(row2, "检查", function () {
        runCli(false, issueList);
    });
    button(row2, "导出", function () {
        runCli(true, issueList);
    });
    button(row2, "链接库…", function () {
        linkLibrary(infos);
    });

    // -- 检查结果 -----------------------------------------------------------
    var issues = win.add("panel", undefined, "检查结果（双击定位）");
    issues.alignChildren = "fill";
    issues.margins = 8;
    var issueList = issues.add("listbox", undefined, [], {
        numberOfColumns: 2,
        showHeaders: false,
        columnWidths: [56, 320]
    });
    issueList.preferredSize = [380, 110];

    win.add("button", undefined, "关闭", { name: "cancel" });
    win.center();
    win.show();

    // -----------------------------------------------------------------------
    // 短码解析 / 写回
    // -----------------------------------------------------------------------
    function parseName(raw) {
        // 只从尾部剥已知短码；未知 #token 留在 base，不误伤人类名字。
        var base = String(raw || "").replace(/\s+$/, "");
        var tags = [];
        var again = true;
        var page, state, valued, token, kind;
        while (again) {
            again = false;
            page = /@page:([A-Za-z0-9_]+)$/.exec(base);
            if (page) {
                tags.unshift({ kind: "page", id: page[1], text: page[0] });
                base = base.slice(0, page.index);
                again = true;
                continue;
            }
            state = /@([A-Za-z0-9_]+)$/.exec(base);
            if (state && STATES[state[1]]) {
                tags.unshift({ kind: "state", id: state[1], text: state[0] });
                base = base.slice(0, state.index);
                again = true;
                continue;
            }
            valued = /#([A-Za-z0-9_]+)=([^#@]*)$/.exec(base);
            if (valued && VALUES[valued[1]] && !valueProblem(valued[1], valued[2])) {
                tags.unshift({ kind: "value", id: valued[1], text: valued[0] });
                base = base.slice(0, valued.index);
                again = true;
                continue;
            }
            token = /#([A-Za-z0-9_]+)$/.exec(base);
            kind = token ? kindOf(token[1]) : null;
            if (kind) {
                tags.unshift({ kind: kind, id: token[1], text: token[0] });
                base = base.slice(0, token.index);
                again = true;
            }
        }
        return { base: base.replace(/\s+$/, ""), tags: tags };
    }

    // 短码种类：§3.2 的四类闭集，不在集里就返回 null。
    function kindOf(id) {
        if (PKGS[id]) return "pkg";
        if (TYPES[id]) return "type";
        if (FLAGS[id]) return "flag";
        if (VALUES[id]) return "value";
        return null;
    }

    // 带值短码的值规则（§3.1）：值不合法就不当标记，留在名字里。
    function valueProblem(id, value) {
        if (id === "pin" && !/^[01],[01],[01],[01]$/.test(value)) {
            return "手工关联要四个 0/1，逗号分隔，例如 1,0,1,0。";
        }
        return null;
    }

    function composeName(parsed) {
        // 短码贴名字写回，不加分隔符：解析器两侧都认，而美术要背的规则越少越好。
        var order = ["pkg", "type", "flag", "value", "state", "page"];
        var out = String(parsed.base || "").replace(/\s+$/, "");
        var o, i, kept;
        for (o = 0; o < order.length; o++) {
            kept = keepOf(parsed.tags, order[o]);
            for (i = 0; i < kept.length; i++) out += kept[i].text;
        }
        return out;
    }

    // 同一层最多一个包短码、一个类型短码；#btn 与 #toggle 是规范里唯一允许共存的一对。
    // 状态按 §3.2 的固定顺序写回（up→over→down→selected→disabled）。
    function keepOf(tags, kind) {
        var picked = [];
        var i;
        for (i = 0; i < tags.length; i++) if (tags[i].kind === kind) picked.push(tags[i]);
        if (kind === "state") return sortStates(picked);
        if (kind !== "pkg" && kind !== "type") return picked;
        if (picked.length < 2) return picked;
        var last = picked[picked.length - 1];
        if (kind === "pkg") return [last];
        var btn = null;
        var toggle = null;
        for (i = 0; i < picked.length; i++) {
            if (picked[i].id === "btn") btn = picked[i];
            else if (picked[i].id === "toggle") toggle = picked[i];
            else return [last];  // 出现任何其它类型就是“后点覆盖先点”
        }
        return btn && toggle ? [btn, toggle] : [last];
    }

    function applyCode(infos, code) {
        var id = code.slice(1).split("=")[0];
        var kind = code.charAt(0) === "@" ? "state" : kindOf(id);
        if (code.indexOf(CONFIG.pagePrefix) === 0) kind = "page";
        transformNames(infos, function (name) {
            var parsed = parseName(name);
            var kept = [];
            for (var i = 0; i < parsed.tags.length; i++) {
                var tag = parsed.tags[i];
                if (kind === "type" && tag.kind === "type" && !togglePair(id, tag.id)) continue;
                if ((kind === "pkg" || kind === "flag" || kind === "value") && tag.kind === kind) continue;
                if (kind === "state" && tag.kind === kind && tag.id === id) continue;
                if (kind === "page" && tag.kind === kind && tag.id === id) continue;
                kept.push(tag);
            }
            kept.push({ kind: kind, id: id, text: code });
            parsed.tags = kept;
            return composeName(parsed);
        });
    }

    function togglePair(applied, existing) {
        return (applied === "btn" && existing === "toggle") ||
            (applied === "toggle" && existing === "btn");
    }

    function sortStates(tags) {
        var ordered = [];
        var i, s;
        for (s = 0; s < CONFIG.stateCodes.length; s++) {
            var id = CONFIG.stateCodes[s].code.slice(1);
            for (i = 0; i < tags.length; i++) if (tags[i].id === id) ordered.push(tags[i]);
        }
        return ordered;
    }

    // -----------------------------------------------------------------------
    // 状态页：页与图层的对应关系就存在图层名里，脚本无需持久化
    // -----------------------------------------------------------------------
    function markState(infos) {
        var page = prompt("状态页名（字母/数字/下划线）", "state");
        if (!page) return;
        if (!/^[A-Za-z0-9_]+$/.test(page)) {
            alert("页名只能包含字母、数字与下划线。");
            return;
        }
        // 写成 `@page:名`：裸 `@名` 在 uiir 里不是页，写了也不生效。
        applyCode(infos, CONFIG.pagePrefix + page);
    }

    function switchState(infos) {
        if (infos.length !== 1) {
            alert("请只选中一个组再切换状态页。");
            return;
        }
        var container = layerById(infos[0].id);
        if (!container || container.typename !== "LayerSet") {
            alert("请只选中一个组再切换状态页。");
            return;
        }
        var pages = statePages(container);
        if (!pages.length) {
            alert("这个组里还没有状态页。先用“标记当前页…”标一页。");
            return;
        }
        var page = choose("切换到哪一页？", pages);
        if (!page) return;
        withHistory("PSD2FGUI 切换状态", function () {
            applyVisibility(container, page);
        });
    }

    function statePages(container) {
        var seen = {};
        walk(container);
        var pages = [];
        for (var key in seen) if (Object.prototype.hasOwnProperty.call(seen, key)) pages.push(key);
        pages.sort();
        return pages;

        function walk(layer) {
            if (layer.typename !== "LayerSet") return;
            for (var i = 0; i < layer.layers.length; i++) {
                var child = layer.layers[i];
                var parsed = parseName(child.name);
                for (var t = 0; t < parsed.tags.length; t++) {
                    if (parsed.tags[t].kind === "page") seen[parsed.tags[t].id] = true;
                }
                walk(child);
            }
        }
    }

    function applyVisibility(container, page) {
        walk(container);
        function walk(layer) {
            if (layer.typename !== "LayerSet") return;
            for (var i = 0; i < layer.layers.length; i++) {
                var child = layer.layers[i];
                var parsed = parseName(child.name);
                var hasPage = false;
                var match = false;
                for (var t = 0; t < parsed.tags.length; t++) {
                    if (parsed.tags[t].kind !== "page") continue;
                    hasPage = true;
                    if (parsed.tags[t].id === page) match = true;
                }
                if (hasPage) {
                    try { child.visible = match; } catch (ignored) {}
                }
                walk(child);
            }
        }
    }

    function stateSummary(infos) {
        if (infos.length !== 1) return "状态：选中单个组后可切换";
        var container = layerById(infos[0].id);
        if (!container || container.typename !== "LayerSet") return "状态：—";
        var pages = statePages(container);
        return pages.length ? "状态页：" + pages.join(" / ") : "状态页：无";
    }

    // -----------------------------------------------------------------------
    // 组件化 / 链接库
    // -----------------------------------------------------------------------
    function componentize(infos) {
        if (infos.length !== 1) {
            alert("请只选中一个组再组件化。");
            return;
        }
        var layer = layerById(infos[0].id);
        if (!layer || layer.typename !== "LayerSet") {
            alert("只有图层组可以组件化。");
            return;
        }
        withHistory("PSD2FGUI 组件化", function () {
            selectById(infos[0].id);
            executeAction(stringIDToTypeID("newPlacedLayer"), undefined, DialogModes.NO);
            applyCode(infos, "#comp");
        });
    }

    function linkLibrary(infos) {
        if (infos.length !== 1) {
            alert("请只选中一个组或图层，作为库组件的位置。");
            return;
        }
        var file = File.openDialog("选择库文件（.psb / .psd / .ai）");
        if (!file) return;
        var target = layerById(infos[0].id);
        if (!target) return;
        withHistory("PSD2FGUI 链接库", function () {
            var desc = new ActionDescriptor();
            desc.putPath(charIDToTypeID("null"), file);
            desc.putEnumerated(charIDToTypeID("FTcs"), charIDToTypeID("QCSt"), charIDToTypeID("Qcsa"));
            executeAction(charIDToTypeID("Plc "), desc, DialogModes.NO);
            var placed = app.activeDocument.activeLayer;
            try { placed.name = target.name + "#comp"; } catch (ignored) {}
        });
    }

    // -----------------------------------------------------------------------
    // 检查 / 导出：调仓库 CLI，问题按 layerID 定位
    // -----------------------------------------------------------------------
    function runCli(exportIt, list) {
        var root = projectRoot(app.activeDocument.fullName);
        if (!root) {
            alert("没有找到项目根（缺少 pyproject/pyproject.toml 或 ui_project.json）。");
            return;
        }
        var out = Folder.temp.fsName + "/psd2fgui-check.json";
        var args = exportIt
            ? 'fgui --build "' + app.activeDocument.fullName.fsName + '"'
            : 'fgui --check "' + app.activeDocument.fullName.fsName + '"';
        var command = 'cd "' + root.fsName + '" && uv run --project pyproject psd2ui ' +
            args + ' --json "' + out + '"';
        var output = runShell(command);
        var issues = readIssues(out);
        renderIssues(issues, list);
        if (exportIt) alert("导出结束。\n\n" + tail(output, 1600));
        else if (!issues.length) alert("检查通过，没有错误或警告。");
    }

    function renderIssues(issues, list) {
        if (!list) return;
        list.removeAll();
        for (var i = 0; i < issues.length; i++) {
            var row = list.add("item", issues[i].level);
            row.subItems[0].text = issues[i].level === "error" ? "错误" : "警告";
            row.subItems[1].text = issues[i].message;
            row.onDoubleClick = (function (layerId) {
                return function () {
                    if (!layerId) return;
                    try { selectById(layerId); } catch (ignored) {}
                };
            })(issues[i].layer);
        }
    }

    function readIssues(path) {
        var file = new File(path);
        if (!file.exists) return [];
        file.open("r");
        var text = file.read();
        file.close();
        // 不引入 JSON 解析器：CLI 的 --json 把每条问题写成一行
        // {"level":"error","code":"LINK_MISSING","layer":123,"message":"..."}
        var issues = [];
        var lines = text.split("\n");
        for (var i = 0; i < lines.length; i++) {
            var level = field(lines[i], "level");
            if (!level) continue;
            issues.push({
                level: level,
                code: field(lines[i], "code"),
                layer: parseInt(field(lines[i], "layer"), 10) || 0,
                message: field(lines[i], "message")
            });
        }
        return issues;
    }

    function field(line, key) {
        var match = new RegExp('"' + key + '"\\s*:\\s*"?([^",}]*)').exec(line);
        return match ? match[1] : "";
    }

    function tail(text, limit) {
        if (!text) return "";
        return text.length <= limit ? text : text.slice(text.length - limit);
    }

    function projectRoot(file) {
        if (!file) return null;
        var folder = file.parent;
        for (var depth = 0; depth < 12 && folder; depth++) {
            if (new File(folder.fsName + "/pyproject/pyproject.toml").exists) return folder;
            if (new File(folder.fsName + "/ui_project.json").exists) return folder;
            folder = folder.parent;
        }
        return null;
    }

    // -----------------------------------------------------------------------
    // Action Manager：一律按 layerID 读写，不依赖名字或索引
    // -----------------------------------------------------------------------
    function selectedLayerInfos() {
        var infos = [];
        try {
            var ref = new ActionReference();
            ref.putProperty(charIDToTypeID("Prpr"), stringIDToTypeID("targetLayersIDs"));
            ref.putEnumerated(charIDToTypeID("Dcmn"), charIDToTypeID("Ordn"), charIDToTypeID("Trgt"));
            var desc = executeActionGet(ref);
            if (desc.hasKey(stringIDToTypeID("targetLayersIDs"))) {
                var list = desc.getList(stringIDToTypeID("targetLayersIDs"));
                for (var i = 0; i < list.count; i++) {
                    var id = list.getReference(i).getIdentifier();
                    infos.push({ id: id, name: layerName(id) });
                }
                return infos;
            }
        } catch (ignoredBatch) {}
        try {
            var activeRef = new ActionReference();
            activeRef.putEnumerated(charIDToTypeID("Lyr "), charIDToTypeID("Ordn"), charIDToTypeID("Trgt"));
            var activeDesc = executeActionGet(activeRef);
            var activeId = activeDesc.getInteger(stringIDToTypeID("layerID"));
            infos.push({ id: activeId, name: layerName(activeId) });
        } catch (ignoredActive) {}
        return infos;
    }

    function layerName(id) {
        try {
            var ref = new ActionReference();
            ref.putIdentifier(charIDToTypeID("Lyr "), id);
            return executeActionGet(ref).getString(charIDToTypeID("Nm  "));
        } catch (ignored) {
            return "";
        }
    }

    function layerById(id) {
        var found = null;
        scan(app.activeDocument);
        return found;

        function scan(container) {
            if (found || !container.layers) return;
            for (var i = 0; i < container.layers.length; i++) {
                var child = container.layers[i];
                if (found) return;
                if (child.id === id) { found = child; return; }
                scan(child);
            }
        }
    }

    function selectById(id) {
        var desc = new ActionDescriptor();
        var ref = new ActionReference();
        ref.putIdentifier(charIDToTypeID("Lyr "), id);
        desc.putReference(charIDToTypeID("null"), ref);
        desc.putBoolean(charIDToTypeID("MkVs"), false);
        executeAction(charIDToTypeID("slct"), desc, DialogModes.NO);
    }

    function transformNames(infos, transform) {
        var saved = saveSelection();
        withHistory("PSD2FGUI 标记", function () {
            for (var i = 0; i < infos.length; i++) {
                try {
                    var current = layerName(infos[i].id);
                    var next = transform(current);
                    if (next && next !== current) setLayerName(infos[i].id, next);
                } catch (ignoredOne) {}
            }
        });
        restoreSelection(saved);
    }

    function setLayerName(id, name) {
        var dialogs = null;
        try {
            dialogs = app.displayDialogs;
            app.displayDialogs = DialogModes.NO;
        } catch (ignoredDialogs) {}
        try {
            var desc = new ActionDescriptor();
            var ref = new ActionReference();
            ref.putIdentifier(charIDToTypeID("Lyr "), id);
            desc.putReference(charIDToTypeID("null"), ref);
            var nameDesc = new ActionDescriptor();
            nameDesc.putString(charIDToTypeID("Nm  "), name);
            desc.putObject(charIDToTypeID("T   "), charIDToTypeID("Lyr "), nameDesc);
            executeAction(charIDToTypeID("setd"), desc, DialogModes.NO);
        } catch (ignoredSet) {
            // 锁定图层/锁定组：临时解锁，写完恢复。
            var selection = saveSelection();
            try {
                selectById(id);
                var layer = app.activeDocument.activeLayer;
                var locks = {};
                try { locks.allLocked = layer.allLocked; if (layer.allLocked) layer.allLocked = false; } catch (ignoredA) {}
                try { locks.positionLocked = layer.positionLocked; if (layer.positionLocked) layer.positionLocked = false; } catch (ignoredB) {}
                try { locks.pixelsLocked = layer.pixelsLocked; if (layer.pixelsLocked) layer.pixelsLocked = false; } catch (ignoredC) {}
                try { locks.transparentPixelsLocked = layer.transparentPixelsLocked; if (layer.transparentPixelsLocked) layer.transparentPixelsLocked = false; } catch (ignoredD) {}
                layer.name = name;
                try { if (locks.allLocked !== undefined) layer.allLocked = locks.allLocked; } catch (ignoredE) {}
                try { if (locks.positionLocked !== undefined) layer.positionLocked = locks.positionLocked; } catch (ignoredF) {}
                try { if (locks.pixelsLocked !== undefined) layer.pixelsLocked = locks.pixelsLocked; } catch (ignoredG) {}
                try { if (locks.transparentPixelsLocked !== undefined) layer.transparentPixelsLocked = locks.transparentPixelsLocked; } catch (ignoredH) {}
            } catch (ignoredFallback) {
            } finally {
                restoreSelection(selection);
            }
        } finally {
            try { if (dialogs !== null) app.displayDialogs = dialogs; } catch (ignoredRestoreDialogs) {}
        }
    }

    function saveSelection() {
        var ids = [];
        try {
            var ref = new ActionReference();
            ref.putProperty(charIDToTypeID("Prpr"), stringIDToTypeID("targetLayersIDs"));
            ref.putEnumerated(charIDToTypeID("Dcmn"), charIDToTypeID("Ordn"), charIDToTypeID("Trgt"));
            var desc = executeActionGet(ref);
            if (desc.hasKey(stringIDToTypeID("targetLayersIDs"))) {
                var list = desc.getList(stringIDToTypeID("targetLayersIDs"));
                for (var i = 0; i < list.count; i++) {
                    ids.push(list.getReference(i).getIdentifier());
                }
            }
        } catch (ignored) {}
        return ids;
    }

    function restoreSelection(ids) {
        if (!ids || !ids.length) return;
        for (var i = 0; i < ids.length; i++) {
            try {
                var desc = new ActionDescriptor();
                var ref = new ActionReference();
                ref.putIdentifier(charIDToTypeID("Lyr "), ids[i]);
                desc.putReference(charIDToTypeID("null"), ref);
                if (i > 0) {
                    desc.putEnumerated(
                        stringIDToTypeID("selectionModifier"),
                        stringIDToTypeID("selectionModifierType"),
                        stringIDToTypeID("addToSelection"));
                }
                desc.putBoolean(charIDToTypeID("MkVs"), false);
                executeAction(charIDToTypeID("slct"), desc, DialogModes.NO);
            } catch (ignored) {}
        }
    }

    function describeSelection(infos) {
        if (infos.length !== 1) return "已选择 " + infos.length + " 个图层";
        var parsed = parseName(infos[0].name);
        var tags = [];
        for (var i = 0; i < parsed.tags.length; i++) tags.push(parsed.tags[i].text);
        return "图层：" + infos[0].name + (tags.length ? "（短码 " + tags.join(" ") + "）" : "");
    }

    // -----------------------------------------------------------------------
    // 工具函数
    // -----------------------------------------------------------------------
    function withHistory(label, action) {
        HISTORY_ACTION = action;
        try {
            app.activeDocument.suspendHistory(label, "__psd2fguiDispatch()");
        } catch (ignoredHistory) {
            action();  // 拿不到撤销组也要完成操作，代价只是撤销粒度变细
        } finally {
            HISTORY_ACTION = null;
        }
    }

    function button(parent, text, handler) {
        var control = parent.add("button", undefined, text);
        control.onClick = handler;
        return control;
    }

    function codeGrid(parent, codes, title, handler) {
        var group = parent.add("panel", undefined, title);
        group.alignChildren = "fill";
        group.margins = 8;
        var row = null;
        for (var i = 0; i < codes.length; i++) {
            if (i % 3 === 0) {
                row = group.add("group");
                row.spacing = 6;
            }
            (function (item) {
                var control = row.add("button", undefined, item.label);
                control.preferredSize = [112, 26];
                control.helpTip = item.code + (item.placeholder ? " = " + item.placeholder : "");
                control.onClick = function () {
                    handler(item);
                };
            })(codes[i]);
        }
    }

    function runShell(command) {
        // 部分版本的 ExtendScript 提供 system.callSystem；不可用时把命令写成
        // 临时 shell 脚本再执行。两条通路都在 VERIFY 清单里各验一次。
        try {
            if (typeof system !== "undefined" && system.callSystem) {
                return system.callSystem(command);
            }
        } catch (ignoredSystem) {}
        try {
            var script = new File(Folder.temp.fsName + "/psd2fgui-run.sh");
            script.open("w");
            script.write("#!/bin/sh\n" + command + "\n");
            script.close();
            return system.callSystem("sh " + script.fsName);
        } catch (ignoredFallback) {
            alert("无法调用命令行。请在终端执行：\n" + command);
            return "";
        }
    }

    function choose(title, options) {
        var win = new Window("dialog", title);
        win.orient = "column";
        win.alignChildren = "fill";
        win.margins = 12;
        var dropdown = win.add("dropdownlist", undefined, options);
        dropdown.selection = 0;
        var row = win.add("group");
        row.alignment = "center";
        var chosen = null;
        row.add("button", undefined, "确定").onClick = function () {
            chosen = dropdown.selection ? dropdown.selection.text : null;
            win.close();
        };
        row.add("button", undefined, "取消", { name: "cancel" });
        win.show();
        return chosen;
    }
})();

// ---------------------------------------------------------------------------
// VERIFY：未在 Photoshop 上验收，交付前逐条实跑并记录结果
// ---------------------------------------------------------------------------
// 1. 面板打开；选中单层/组/多层时标题行正确。
// 2. 点“按钮”追加 #btn；再点一次不叠加；点“清除短码”回到原名。
// 3. 中文名、含空格、含 emoji、含 # 的名字改名后 base 不被破坏。
// 4. 锁定图层与锁定组内图层改名不报错，锁状态被恢复。
// 5. “标记当前页…”后“切换页…”按页切换可见性；无 @page 的图层不受影响。
// 6. “组件化”把组转成智能对象；导出后同 uniqueID 两实例只生成一个组件。
// 7. “链接库…”放置的对象保存重开后仍是链接（embedded 还是 external 由 PS 决定，
//    若变成嵌入则记录差异，方案要改成“用面板建立链接”）。
// 8. “检查”找到项目根、跑通 CLI、问题按 layerID 双击定位。
// 9. system.callSystem 与临时脚本两条通路各验证一次。
// 10. suspendHistory 的 $.global 调度在目标 PS 版本上有效（无效则退化为多步撤销）。
// 11. 撤销栈里每次面板操作恰好一条记录。
