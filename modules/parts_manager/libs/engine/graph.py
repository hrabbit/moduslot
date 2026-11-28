"""Generic Layer 2 port-to-port topological graph and BFS/DFS traversal routines."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PortNode:
    """Identifies a specific Layer 2 connection port on a placed piece."""

    piece_id: str
    port_id: str


@dataclass(frozen=True)
class PortEdge:
    """Undirected topological mating edge between two Layer 2 connection ports."""

    node_a: PortNode
    node_b: PortNode


@dataclass
class TrackTopologyGraph:
    """Brand-agnostic Layer 2 port-to-port adjacency graph with BFS/DFS traversal."""

    _adjacency: dict[str, set[str]] = field(default_factory=dict)
    _edges: list[PortEdge] = field(default_factory=list)

    def add_piece(self, piece_id: str) -> None:
        """Ensure ``piece_id`` is present as a vertex in the graph."""
        self._adjacency.setdefault(piece_id, set())

    def connect(self, piece_a: str, port_a: str, piece_b: str, port_b: str) -> PortEdge:
        """Record a bidirectional connection between two piece ports."""
        self.add_piece(piece_a)
        self.add_piece(piece_b)
        self._adjacency[piece_a].add(piece_b)
        self._adjacency[piece_b].add(piece_a)
        edge = PortEdge(PortNode(piece_a, port_a), PortNode(piece_b, port_b))
        self._edges.append(edge)
        return edge

    def neighbors(self, piece_id: str) -> set[str]:
        """Return the directly connected neighbor piece IDs for ``piece_id``."""
        return set(self._adjacency.get(piece_id, ()))

    def edges(self) -> list[PortEdge]:
        """Return all recorded port-to-port mating edges."""
        return list(self._edges)

    def bfs_connected_component(self, start_piece_id: str) -> list[str]:
        """Return all piece IDs reachable from ``start_piece_id`` in BFS order."""
        if start_piece_id not in self._adjacency:
            return []
        visited: set[str] = {start_piece_id}
        order: list[str] = []
        queue: deque[str] = deque([start_piece_id])
        while queue:
            current = queue.popleft()
            order.append(current)
            for neighbor in sorted(self._adjacency.get(current, ())):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        return order

    def dfs_traversal(self, start_piece_id: str) -> list[str]:
        """Return all piece IDs reachable from ``start_piece_id`` in iterative DFS order."""
        if start_piece_id not in self._adjacency:
            return []
        visited: set[str] = set()
        order: list[str] = []
        stack: list[str] = [start_piece_id]
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            order.append(current)
            for neighbor in sorted(self._adjacency.get(current, ()), reverse=True):
                if neighbor not in visited:
                    stack.append(neighbor)
        return order

    def find_connected_components(self) -> list[list[str]]:
        """Partition all pieces in the graph into connected islands."""
        seen: set[str] = set()
        components: list[list[str]] = []
        for piece_id in sorted(self._adjacency.keys()):
            if piece_id in seen:
                continue
            comp = self.bfs_connected_component(piece_id)
            seen.update(comp)
            components.append(comp)
        return components

    def is_closed_loop(self, start_piece_id: str) -> bool:
        """Return True if the component containing ``start_piece_id`` contains a cycle."""
        component = self.bfs_connected_component(start_piece_id)
        if len(component) < 2:
            return False
        comp_set = set(component)
        edge_count = sum(
            1
            for edge in self._edges
            if edge.node_a.piece_id in comp_set and edge.node_b.piece_id in comp_set
        )
        return edge_count >= len(comp_set)


__all__ = [
    "PortEdge",
    "PortNode",
    "TrackTopologyGraph",
]
