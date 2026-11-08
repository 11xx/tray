// The screen module under node, with stub imports, for the kit's tests.
//
//   node kit.mjs WASM < PROGRAM
//
// PROGRAM is JSON: {"steps": [...]}, each step one of
//   {"state": VIEW}             writes VIEW with the app's state.js writer
//   {"clock": MS}               sets what now_ms answers
//   {"level": X}                kit_level(X)
//   {"activate": NAME}          kit_activate on the first node named NAME
//   {"frame": [W, H, SCROLL]}   kit_frame, recording the frame
// and the answer, on stdout, is the frames recorded: {commands,
// contentHeight, cover, tree, fields, wake, error}. Text measures as 0.55
// of its size per character and a line as 1.2 times its size, so layout is
// the same on every machine.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const phone = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "src", "tray", "phone");
const { writeState } = await import(join(phone, "state.js"));
const { readFrame } = await import(join(phone, "draw.js"));
const { readTree } = await import(join(phone, "tree.js"));

const [wasm] = process.argv.slice(2);
const program = JSON.parse(readFileSync(0, "utf8"));
const decoder = new TextDecoder();
let memory = null;
let clock = 0;
const imports = {
  kit: {
    measure_text: (address, length, size) =>
      [...decoder.decode(new Uint8Array(memory.buffer, address, length))].length * size * 0.55,
    line_height: (size) => size * 1.2,
    now_ms: () => clock,
  },
};
const { instance } = await WebAssembly.instantiate(readFileSync(wasm), imports);
const kit = instance.exports;
memory = kit.memory;

const frames = [];
for (const step of program.steps) {
  if ("state" in step) writeState(memory, kit.kit_state(), step.state);
  if ("clock" in step) clock = step.clock;
  if ("level" in step) kit.kit_level(step.level);
  if ("activate" in step) {
    const nodes = readTree(memory, kit.kit_tree());
    kit.kit_activate(nodes.findIndex((node) => node.name === step.activate));
  }
  if ("frame" in step) {
    const [width, height, scroll] = step.frame;
    const frame = readFrame(memory, kit.kit_frame(width, height, scroll));
    frames.push({
      commands: frame.commands,
      contentHeight: frame.contentHeight,
      cover: frame.cover,
      tree: readTree(memory, kit.kit_tree()),
      fields: [0, 1].map((field) => [...new Float32Array(memory.buffer, kit.kit_field_rect(field), 4)]),
      wake: kit.kit_wake(),
      error: kit.kit_error(),
    });
  }
}
process.stdout.write(JSON.stringify(frames));
