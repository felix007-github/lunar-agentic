import { writeFile } from "node:fs/promises";
import { GatewayAiProvider } from "../../ai-service/src/providers/gateway-ai-provider.ts";
import { aiEditRequestSchema, createAiTransportResponse } from "../../ai-service/src/protocol/lunar-ai-edit-v1.ts";
import * as f from "../../ai-service/test/fixtures.ts";

const cases = [];
const summary = {kind:"document_summary",title:"Content Summary",overview:"The Act defines duties.",keyPoints:["The Minister issues notices."],summary:"Summarize the Act"};
const add = (name, request, output, more=[]) => cases.push({name, request, outputs:[output,...more]});
const edit = (request, operations) => ({...request, allowedOperations:operations});
add("text",f.createRequest(),{kind:"replace_selection",replacementText:"Gamma",summary:"Change text"});
add("multi-text",f.createMultiTextRequest(),{kind:"replace_selection",replacementText:"Gamma",summary:"Change text"});
add("multi-block",f.createMultiBlockTextRequest(),{kind:"replace_selection",replacementText:"Delta",summary:"Merge blocks"});
add("multi-block-newline",f.createMultiBlockTextRequest(),{kind:"replace_selection",replacementText:"Delta\nEpsilon",summary:"Unsafe blocks"});
add("format",edit(f.createRequest(),["format_selection"]),{kind:"format_selection",addTags:["b","i"],removeTags:[],summary:"Format"});
add("legacy-wrap",edit(f.createRequest(),["wrap_selection"]),{kind:"format_selection",addTags:["b"],removeTags:[],summary:"Format"});
add("format-surrogate",{...edit(f.createRequest(),["format_selection"]),instruction:"Make the selected text bold"},{kind:"replace_selection",replacementText:"**Beta**",summary:"Format"});
add("format-unsafe",{...edit(f.createRequest(),["format_selection"]),instruction:"Make the selected text bold"},{kind:"replace_selection",replacementText:"<b class='x'>Beta</b>",summary:"Unsafe format"});
add("math",f.createMathRequest(),{kind:"set_math_latex",latex:"x^3",summary:"Correct formula"});
add("insert-math",edit(f.createRequest(),["insert_math"]),{kind:"insert_math",placement:"before",latex:"x^3",summary:"Insert formula"});
add("math-candidate",f.createMathCandidateRequest(),{kind:"set_math_candidate",candidateId:"math-candidate-1",latex:"x^3",summary:"Correct formula"});
add("candidate",f.createDocumentCandidateRequest(),{kind:"replace_candidate",candidateId:"candidate-2",replacementText:"Beta is defined.",summary:"Shorten"});
add("missing-candidate",f.createDocumentCandidateRequest(),{kind:"replace_candidate",candidateId:"missing",replacementText:"New",summary:"Bad target"});
const batch = {kind:"edit_batch",edits:[{kind:"replace_candidate",candidateId:"candidate-1",replacementText:"First revised fact."},{kind:"replace_candidate",candidateId:"candidate-2",replacementText:"Second revised fact."}],summary:"Rewrite facts"};
add("node-batch",f.createNodeCandidateRequest(),batch);
add("node-incomplete",{...f.createNodeCandidateRequest(),context:{...f.createNodeCandidateRequest().context,editCandidatesTruncated:true}},batch);
add("batch-overlap",f.createNodeCandidateRequest(),{...batch,edits:[batch.edits[0],batch.edits[0]]});
const literal = {kind:"replace_all_text",matchText:"prepared by",replacementText:"issued by",summary:"Replace all"};
add("literal-all",f.createBatchReplaceRequest(),literal);
add("literal-discovery",{...f.createBatchReplaceRequest(),context:{...f.createBatchReplaceRequest().context,editCandidatesTruncated:true}},literal);
const mismatch = f.createBatchReplaceRequest();
mismatch.context.editCandidatesCompleteForLiteral = {matchText:"prepared by",replacementText:"issued by"};
add("literal-intent-mismatch",mismatch,{...literal,replacementText:"something else"});
const emoji = f.createBatchReplaceRequest();
emoji.context.editCandidates = [{candidateId:"candidate-1",tagName:"p",text:"😀prepared by",target:{sourceKey:"text-1",from:4,to:17,expectedText:"😀prepared by"}}];
add("literal-utf16",emoji,literal);
const formatAll = {kind:"format_all_text",matchText:"prepared by",targetScope:"matches",addTags:["b"],removeTags:[],summary:"Format all"};
add("literal-format",edit(f.createBatchReplaceRequest(),["format_selection"]),formatAll);
add("literal-format-discovery",{...edit(f.createBatchReplaceRequest(),["format_selection"]),context:{...f.createBatchReplaceRequest().context,editCandidatesTruncated:true}},formatAll);
const blocks = edit(f.createBatchReplaceRequest(),["format_selection"]);
blocks.context.editCandidates = blocks.context.editCandidates.slice(0,2);
blocks.context.editCandidatesCompleteForLiteralFormatting = {...formatAll};
delete blocks.context.editCandidatesCompleteForLiteralFormatting.kind;
delete blocks.context.editCandidatesCompleteForLiteralFormatting.summary;
blocks.context.editCandidatesCompleteForLiteralFormatting.targetScope = "containing-blocks";
add("containing-blocks",blocks,{...formatAll,targetScope:"containing-blocks"});
add("batch-format",edit(f.createNodeCandidateRequest(),["format_selection"]),{kind:"edit_batch",edits:[{kind:"format_candidate",candidateId:"candidate-1",addTags:["b"],removeTags:[]},{kind:"format_candidate",candidateId:"candidate-2",addTags:[],removeTags:["i"]}],summary:"Format facts"});
add("summary",f.createDocumentStructureRequest(),summary);
add("summary-map",f.createSummaryChunkRequest(),summary);
add("summary-map-tolerant",f.createSummaryChunkRequest(),JSON.stringify({overview:"A document chunk.",key_points:["A key point."],providerMetadata:"ignored"}));
add("summary-reduce",f.createSummaryReduceRequest(),summary);
add("summary-bullets",f.createSummaryReduceRequest(),"# Content Summary\nThe Act defines duties.\n- The Minister issues notices.");
add("summary-repair",f.createSummaryChunkRequest(),"invalid output",[summary]);
add("summary-english-repair",f.createDocumentStructureRequest(),{...summary,overview:"这是一段摘要"},[summary]);
add("no-op-repair",f.createRequest(),{kind:"replace_selection",replacementText:"Beta",summary:"No change"},[{kind:"replace_selection",replacementText:"Gamma",summary:"Changed"}]);
add("scope",{...f.createRequest(),requestMode:"scope-resolution"},{scope:"document",summary:"Need the document"});
add("scope-chat",{...f.createRequest(),requestMode:"scope-resolution"},{kind:"message",message:"Hello!"});
add("plain-chat",{...f.createRequest(),requestMode:"edit"},"Hello!");

const normalize = value => {
  if (Array.isArray(value)) return value.map(normalize);
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value)
    .filter(([key])=>!["operationId","proposalId"].includes(key)).map(([key,val])=>[key,normalize(val)]));
  return value;
};
for (const test of cases) {
  const context = test.request.context;
  const size = (context.editCandidates ?? []).reduce((n,c)=>n+c.text.length+(c.blockText?.length??0),0)
    + (context.documentStructure?.blocks ?? []).reduce((n,b)=>n+(b.text?.length??0)+(b.latex?.length??0),0)
    + (context.documentSummaryParts ?? []).reduce((n,p)=>n+p.overview.length+p.keyPoints.reduce((a,b)=>a+b.length,0),0);
  if (context.budget) context.budget.usedContentCharacters = Math.max(context.budget.usedContentCharacters,size);
  test.request = aiEditRequestSchema.parse(test.request);
  let call = 0;
  test.messages = [];
  const provider = new GatewayAiProvider({async complete(request) {
    test.messages.push(request.messages);
    const value = test.outputs[Math.min(call++,test.outputs.length-1)];
    return {content:typeof value === "string" ? value : JSON.stringify(value)};
  }});
  try {
    test.expected = normalize(createAiTransportResponse(test.request,await provider.respond(test.request,{signal:new AbortController().signal})));
  } catch(error) {
    throw new Error(`${test.name}: ${error.message}`);
  }
}
await writeFile(new URL("../tests/fixtures/provider-parity.json",import.meta.url),JSON.stringify(cases,null,2)+"\n");
console.log(`Exported ${cases.length} real legacy-provider results for Python parity tests.`);
