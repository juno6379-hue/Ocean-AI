"""Distance-kNN temporal graph engineering variants; no copied upstream code.

STGCN uses causal gated temporal -> spatial graph -> causal gated temporal
blocks. This is a small explicit variant, not a numerical reproduction of the
original Chebyshev STGCN. Geometric adjacency is not hydrodynamic connectivity.
"""
from __future__ import annotations

import numpy as np
import torch
from torch import nn
from torch.nn import functional as functional


def distance_graph(metadata, *, k=2):
    nodes = metadata.get("node_ids", [])
    raw = metadata.get("coordinates", [])
    coordinates = np.asarray([[v["latitude"], v["longitude"]] if isinstance(v, dict) else v for v in raw], dtype=np.float64)
    if len(nodes) < 3 or len(set(nodes)) != len(nodes) or coordinates.shape != (len(nodes), 2):
        raise ValueError("FUSION_GRAPH_REQUIRES_THREE_EXACT_CODE_COORDINATES")
    if not np.isfinite(coordinates).all() or np.any(np.abs(coordinates[:, 0]) > 90) or np.any(np.abs(coordinates[:, 1]) > 180):
        raise ValueError("FUSION_GRAPH_COORDINATES_INVALID")
    if type(k) is not int or not 1 <= k < len(nodes):
        raise ValueError("FUSION_GRAPH_K_INVALID")
    lat, lon = np.deg2rad(coordinates).T
    a = np.sin((lat[:, None] - lat[None]) / 2) ** 2 + np.cos(lat[:, None]) * np.cos(lat[None]) * np.sin((lon[:, None] - lon[None]) / 2) ** 2
    distance = 6371.0088 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))
    adjacency = np.zeros_like(distance)
    if not (distance > 1e-8).any():
        raise ValueError("FUSION_GRAPH_ALL_COORDINATES_COINCIDENT")
    # Inverse physical distance, deterministic ties; keep exact-code identities.
    for n in range(len(nodes)):
        order = np.argsort(np.where(np.arange(len(nodes)) == n, np.inf, distance[n]), kind="stable")[:k]
        adjacency[n, order] = 1 / np.maximum(distance[n, order], .001)
        adjacency[n] /= adjacency[n].sum()
    return adjacency, distance


class GraphMix(nn.Module):
    def __init__(self, width, adjacency):
        super().__init__()
        self.register_buffer("adjacency", torch.as_tensor(adjacency, dtype=torch.float32))
        self.edge_logits = nn.Parameter(torch.zeros(self.adjacency.shape))
        self.self_linear = nn.Linear(width, width)
        self.neighbor_linear = nn.Linear(width, width, bias=False)

    def forward(self, value):
        # value [..., N, width]. No target or future-neighbor argument exists.
        weights = self.adjacency * torch.sigmoid(self.edge_logits)
        neighbor = torch.einsum("ij,...jk->...ik", weights, value)
        return self.self_linear(value) + self.neighbor_linear(neighbor)


class GatedTemporal(nn.Module):
    def __init__(self, inputs, outputs, kernel=3):
        super().__init__()
        self.kernel = kernel
        self.gated = nn.Conv2d(inputs, 2 * outputs, (1, kernel))
        self.residual = nn.Conv2d(inputs, outputs, 1) if inputs != outputs else nn.Identity()

    def forward(self, value):
        content, gate = self.gated(functional.pad(value, (self.kernel - 1, 0, 0, 0))).chunk(2, dim=1)
        return (content + self.residual(value)) * torch.sigmoid(gate)


class SpatioTemporalBlock(nn.Module):
    def __init__(self, inputs, hidden, adjacency):
        super().__init__()
        self.before = GatedTemporal(inputs, hidden)
        self.graph = GraphMix(hidden, adjacency) if adjacency is not None else None
        self.after = GatedTemporal(hidden, hidden)

    def forward(self, value):
        value = self.before(value)
        if self.graph is not None:
            value = self.graph(value.permute(0, 3, 2, 1)).permute(0, 3, 2, 1)
        return self.after(torch.relu(value))


class TemporalNetwork(nn.Module):
    def __init__(self, model_id, features, hidden, horizons, dimensions, adjacency=None):
        super().__init__()
        self.model_id, self.horizons, self.dimensions = model_id, horizons, dimensions
        if model_id in {"TemporalGNN", "TemporalGRU"}:
            self.temporal = nn.GRU(features, hidden, batch_first=True)
            self.graph = GraphMix(hidden, adjacency) if model_id == "TemporalGNN" else None
        else:
            self.blocks = nn.Sequential(SpatioTemporalBlock(features, hidden, adjacency),
                                        SpatioTemporalBlock(hidden, hidden, adjacency))
        self.head = nn.Linear(hidden, horizons * dimensions)

    def forward(self, value):
        origins, nodes, lookback, features = value.shape
        if hasattr(self, "temporal"):
            _, state = self.temporal(value.reshape(origins * nodes, lookback, features))
            hidden = state[-1].reshape(origins, nodes, -1)
            if self.graph is not None:
                hidden = torch.relu(self.graph(hidden))
        else:
            hidden = self.blocks(value.permute(0, 3, 1, 2))[..., -1].permute(0, 2, 1)
        return self.head(hidden).reshape(origins, nodes, self.horizons, self.dimensions)
