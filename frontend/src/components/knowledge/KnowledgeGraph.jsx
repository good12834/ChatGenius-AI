import { useMemo } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
} from "@xyflow/react";

import "@xyflow/react/dist/style.css";

const typeColors = {
  PERSON: "#2563eb",
  ORGANIZATION: "#16a34a",
  LOCATION: "#d97706",
  PRODUCT: "#9333ea",
  TECHNOLOGY: "#0891b2",
  DATE: "#db2777",
  EVENT: "#ea580c",
  CONCEPT: "#64748b",
  OTHER: "#6b7280",
};

function EntityNode({ data }) {
  const color = typeColors[data.entity_type] || "#6b7280";

  return (
    <div
      className="min-w-40 max-w-56 rounded-xl border bg-white p-3 text-slate-900 shadow-md"
      style={{ borderColor: color }}
    >
      <Handle type="target" position={Position.Top} />

      <div className="mb-1 text-xs font-semibold" style={{ color }}>
        {data.entity_type}
      </div>

      <div className="font-semibold">{data.name}</div>

      {data.description && (
        <p className="mt-1 text-xs text-slate-500">{data.description}</p>
      )}

      <div className="mt-2 text-xs text-slate-400">
        {data.mention_count || 0} document mentions
      </div>

      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}

const nodeTypes = {
  entity: EntityNode,
};

export default function KnowledgeGraph({ graphData, loading }) {
  const nodes = useMemo(() => {
    const sourceNodes = graphData?.nodes || [];

    const columns = 3;
    const horizontalGap = 270;
    const verticalGap = 190;

    return sourceNodes.map((entity, index) => ({
      id: String(entity.id),
      type: "entity",
      position: {
        x: (index % columns) * horizontalGap,
        y: Math.floor(index / columns) * verticalGap,
      },
      data: entity,
    }));
  }, [graphData]);

  const edges = useMemo(() => {
    return (graphData?.edges || []).map((edge) => ({
      id: String(edge.id),
      source: String(edge.source),
      target: String(edge.target),
      label: edge.label,
      animated: false,
      style: {
        stroke: "#94a3b8",
        strokeWidth: 2,
      },
      labelStyle: {
        fill: "#64748b",
        fontSize: 11,
      },
    }));
  }, [graphData]);

  if (loading) {
    return <div className="p-8 text-center text-slate-500">Loading knowledge graph...</div>;
  }

  if (!nodes.length) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 p-10 text-center dark:border-slate-700">
        <h3 className="font-semibold">No graph data yet</h3>
        <p className="mt-2 text-sm text-slate-500">
          Extract entities from your processed documents to build a graph.
        </p>
      </div>
    );
  }

  return (
    <div className="h-[650px] w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-800">
      <ReactFlow
        key={`${nodes.length}-${edges.length}-${nodes[0]?.id || "empty"}`}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2 }}
      >
        <Background />
        <Controls />
        <MiniMap
          nodeColor={(node) =>
            typeColors[node.data?.entity_type] || "#94a3b8"
          }
        />
      </ReactFlow>
    </div>
  );
}
