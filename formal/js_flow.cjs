// Parse stdin without loading project modules or executing application scripts.
const fs = require("node:fs");
const { Linter } = require(process.argv[2]);
const paths = [];
const stack = [];
const locations = new Map();
const linter = new Linter();
const rule = {
  create() {
    function remember(segment, node) {
      locations.set(segment.id, node.loc.start.line);
    }
    return {
      onCodePathStart(path, node) { stack.push({path, line: node.loc.start.line}); },
      onCodePathSegmentStart: remember,
      onUnreachableCodePathSegmentStart: remember,
      onCodePathEnd(path) {
        const {line} = stack.pop();
        const nodes = [];
        path.traverseSegments(segment => nodes.push({
          id: segment.id, line: locations.get(segment.id) || line,
          next: segment.nextSegments.map(next => next.id)
        }));
        paths.push({name: path.id, entry:path.initialSegment.id, nodes});
      }
    };
  }
};
const results = linter.verify(fs.readFileSync(0,"utf8"), [{
  files:["**/*.{js,cjs}"],
  languageOptions:{ecmaVersion:"latest",sourceType:"script"},
  plugins:{flow:{rules:{capture:rule}}},
  rules:{"flow/capture":"error"}
}], {filename:"input.js"});
if (results.length) throw Error(JSON.stringify(results));
process.stdout.write(JSON.stringify(paths));
