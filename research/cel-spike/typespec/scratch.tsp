// Variables for the language-level conformance cases. JSON Schema route only: `unknown` has no protobuf field type.
import "@typespec/json-schema";
import "./main.tsp";

using TypeSpec.JsonSchema;

@jsonSchema
namespace Scratch;

model ScratchActivation {
  n: int32;
  k: int32;
  d: float64;
  s: string;
  b: boolean;
  ns: int32[];
  ss: string[];
  m: Record<int32>;
  t1: string;
  t2: string;
  part: Act.Part;
  parts: Act.Part[];
  anything: unknown;
}
