// The PS panel is the only writer of the marker syntax, and it has no runtime
// test: ExtendScript needs Photoshop.  Its name grammar is pure string work
// though, so this reads the *real* `FGUIZeroNaming.jsx`, lifts `parseName` /
// `composeName` out of it verbatim, and asserts the two rules the pipeline
// depends on:
//
//   1. composing writes the tag flush against the name (`按钮#btn`), so what the
//      panel produces is what `markers.parse` reads back -- no separator for an
//      artist to forget;
//   2. composing is idempotent: cleaning a name twice must not stack tags;
//   3. the panel's vocabulary is `docs/psd-spec.md` §3.2: the same codes, the
//      same value rules (`#pin`), the same states and `@page:` form, and the
//      `#btn`+`#toggle` exemption.
//
// Run: node pyproject/scripts/check_marker_panel.mjs

import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const here = dirname(fileURLToPath(import.meta.url));
const source = resolve(here, "..", "..", "Tools", "PSScripts", "FGUIZeroNaming.jsx");

function extract(text, startPattern, label) {
    const start = text.search(startPattern);
    if (start < 0) throw new Error(`check_marker_panel: 找不到 ${label}`);
    return start;
}

function functionBody(text, name) {
    const start = extract(text, new RegExp(`function ${name}\\s*\\(`), `function ${name}`);
    let depth = 0;
    let opened = false;
    for (let i = start; i < text.length; i += 1) {
        const character = text[i];
        if (character === "{") {
            depth += 1;
            opened = true;
        } else if (character === "}") {
            depth -= 1;
            if (opened && depth === 0) return text.slice(start, i + 1);
        }
    }
    throw new Error(`check_marker_panel: ${name} 没有闭合的花括号`);
}

const text = readFileSync(source, "utf8");
// The data the functions read: CONFIG, TYPES/FLAGS/VALUES and the loop that
// fills TYPES.  Lifted as the contiguous region they occupy so the constants
// cannot drift from the file under test.
const configStart = extract(text, /var CONFIG\s*=\s*\{/, "var CONFIG");
const typesEnd = text.indexOf("})();", extract(text, /var TYPES\s*=/, "var TYPES"));
if (typesEnd < 0) throw new Error("check_marker_panel: 找不到 TYPES 的初始化循环");
const data = text.slice(configStart, typesEnd + "})();".length);

// The extracted functions are the file under test, so they have to be evaluated;
// a committed copy would be able to pass while the panel is broken.
const context = vm.createContext({});
const sandbox = vm.runInContext(
    `
${data}
${functionBody(text, "kindOf")}
${functionBody(text, "sortStates")}
${functionBody(text, "keepOf")}
${functionBody(text, "valueProblem")}
${functionBody(text, "parseName")}
${functionBody(text, "composeName")}
({ parseName: parseName, composeName: composeName });
`,
    context,
);

const { parseName, composeName } = sandbox;

const failures = [];

function check(description, actual, expected) {
    if (actual !== expected) {
        failures.push(`${description}\n  预期: ${JSON.stringify(expected)}\n  实际: ${JSON.stringify(actual)}`);
    }
}

function tag(kind, id, textValue) {
    return { kind, id, text: textValue };
}

// 1. composing is flush: the tag is what the reader accepts, with no separator.
check(
    "贴写不加分隔符",
    composeName(parseName("按钮#btn")),
    "按钮#btn",
);
check(
    "清理一次的名字再清理仍是同一个",
    composeName(parseName(composeName(parseName("按钮#btn")))),
    "按钮#btn",
);
check(
    "多个标签按 类型→标志→值→状态 排序",
    composeName({
        base: "面板",
        tags: [tag("state", "down", "@down"), tag("flag", "keep", "#keep"), tag("type", "btn", "#btn")],
    }),
    "面板#btn#keep@down",
);
check(
    "没有人类名字时不写前导字符",
    composeName({ base: "", tags: [tag("type", "btn", "#btn")] }),
    "#btn",
);
check(
    "base 尾部的空格不会留下",
    composeName(parseName("按钮 #btn")),
    "按钮#btn",
);
check(
    "面板读贴写与读空格一致",
    parseName("CopyEntry#screen").base,
    parseName("CopyEntry #screen").base,
);
check(
    "带值标签贴写也能读回",
    composeName(parseName("文字#slot=title")),
    "文字#slot=title",
);

// 3. 词表与 docs/psd-spec.md §3.2 对齐。
check("lib 是结构短码", String(parseName("库#lib").tags.length), "1");
check("override 是带值短码", String(parseName("图片#override=icon").tags.length), "1");
check("合法 pin 值被读出", String(parseName("按钮#pin=1,0,1,0").tags.length), "1");
check("pin 值不足四位不算标记", String(parseName("按钮#pin=1,0,1").tags.length), "0");
check("pin 值非 0/1 不算标记", String(parseName("按钮#pin=bad").tags.length), "0");
check("非法 pin 值原样留在名字里", composeName(parseName("按钮#pin=bad")), "按钮#pin=bad");
check("大写 code 不是标记", String(parseName("按钮#Btn").tags.length), "0");

// 状态与页（§3.1 语法）。
check("状态贴写读回", composeName(parseName("底板@down")), "底板@down");
check("状态被识别", parseName("底板@down").tags[0].kind, "state");
check("多个状态按固定顺序写回", composeName(parseName("底板@disabled@up")), "底板@up@disabled");
check("页名带 page: 前缀", composeName(parseName("底板 @page:pressed")), "底板@page:pressed");
check("页不是状态", parseName("底板@page:pressed").tags[0].kind, "page");
check(
    "类型→状态→页 的完整名字",
    composeName(parseName("底板#btn@up@page:pressed")),
    "底板#btn@up@page:pressed",
);

// #btn 与 #toggle 同层是规范允许的组合（开关 = 带勾选态的按钮）。
check(
    "btn 与 toggle 共存",
    composeName({ base: "开关", tags: [tag("type", "btn", "#btn"), tag("type", "toggle", "#toggle")] }),
    "开关#btn#toggle",
);
check("共存与出现顺序无关", composeName(parseName("开关#toggle#btn")), "开关#btn#toggle");
check("其它类型仍然互斥", composeName(parseName("面板#btn#list")), "面板#list");
if (failures.length) {
    console.error("check_marker_panel: FAIL");
    for (const failure of failures) console.error(` - ${failure}`);
    process.exit(1);
}
console.log("check_marker_panel: ok");
