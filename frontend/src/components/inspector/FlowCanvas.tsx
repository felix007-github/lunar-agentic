import type { RefObject } from 'react';
import type { FlowEdge, FlowGraph, FlowNode } from '../../types/flows';
import { flowNodeStatuses as statuses } from '../../models/flows.js';

function edgeShape(edge: FlowEdge, a: FlowNode, b: FlowNode) {
  if (edge.route === 'round') { const y = b.y - 35; return { path: `M${a.x},${a.y + 66} H18 V${y} H${b.x + 115} V${b.y}`, x: 145, y: y - 10 }; }
  if (edge.route === 'bottom') { const y = 690; return { path: `M${a.x + 115},${a.y + 132} V${a.y + 175} H${a.x - 35} V${y} H${b.x + 115} V${b.y + 132}`, x: (a.x + b.x) / 2 + 115, y: y - 12 }; }
  if (edge.route === 'side') { const x = a.x + 265; return { path: `M${a.x + 115},${a.y + 132} H${x} V${b.y - 25} H${b.x + 115} V${b.y}`, x: x + 12, y: (a.y + b.y) / 2 }; }
  if (a.y === b.y) { const right = b.x > a.x, x1 = a.x + (right ? 230 : 0), x2 = b.x + (right ? 0 : 230); return { path: `M${x1},${a.y + 66} H${x2}`, x: (x1 + x2) / 2, y: a.y + 54 }; }
  const y = (a.y + 132 + b.y) / 2;
  return { path: `M${a.x + 115},${a.y + 132} V${y} H${b.x + 115} V${b.y}`, x: (a.x + b.x) / 2 + 125, y: y - 10 };
}

export function FlowCanvas({ graph, zoom, selectedId, select, hasActive, viewportRef }: {
  graph: FlowGraph; zoom: number; selectedId?: string; select: (id: string) => void;
  hasActive: boolean; viewportRef: RefObject<HTMLDivElement | null>;
}) {
  return <div className="viewport" id="viewport" ref={viewportRef} aria-label="对话流程图"><div id="sizer" style={{ width: graph.width * zoom, height: graph.height * zoom }}><div id="canvas" style={{ width: graph.width, height: graph.height, transform: `scale(${zoom})` }}>
          {graph.nodes.length ? <>
            <svg width={graph.width} height={graph.height} aria-hidden="true"><defs><marker id="flow-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10Z" fill="var(--flow-edge-active, #83a093)" /></marker></defs>
              {graph.edges.map((edge, index) => { const a = graph.nodes.find(node => node.id === edge.from), b = graph.nodes.find(node => node.id === edge.to); if (!a || !b) return null; const shape = edgeShape(edge, a, b); return <g key={index} className={'edge' + (edge.active ? ' active' : '')}><path d={shape.path} markerEnd="url(#flow-arrow)" />{edge.label && <text x={shape.x} y={shape.y} textAnchor="middle">{edge.label}</text>}</g>; })}
            </svg>
            {graph.groups?.map(group => <div className="round-label" key={group.id} style={{ top: group.y }}>{group.title} · {group.description}</div>)}
            {graph.nodes.map(node => <button className={`flow-node ${node.status} ${node.id === selectedId ? 'selected' : ''}`} data-node={node.id} aria-pressed={node.id === selectedId} key={node.id} style={{ left: node.x, top: node.y }} onClick={() => select(node.id)}><span className="node-state">{statuses[node.status] || node.status}</span><strong>{node.title}</strong><span className="description">{node.description}</span></button>)}
          </> : <p className="empty">{hasActive ? '这段对话还没有采集到流程，请稍后刷新。' : '暂无业务对话。先在法律搜索页开始对话，再刷新。'}</p>}
        </div></div></div>;
}
