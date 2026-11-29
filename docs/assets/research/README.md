# Apollo SVG diagrams

Extracted from the immediately preceding Apollo architecture synthesis response (29 November 2026).

All 25 explicitly authored SVG diagrams are included. Repeated/conditional graph variants are expanded into separate SVGs. The original SVG geometry, viewBox, labels, and authored colors are preserved; a default dark ink color and sans-serif font are supplied for standalone rendering. SVGs have transparent backgrounds. Titles/descriptions have been added as SVG metadata. UI boxes, interactive controls, charts rendered outside SVG, and asynchronously sourced photos are excluded. All visualizations are conceptual unless otherwise indicated.

## Manifest

| File | Report section | Description |
|---|---|---|
| `01_traditional_deep_learning.svg` | 1 | Traditional deep learning: Conceptual network illustrating optimization of weights, activations, layers and attention. |
| `02_apollo_research_space.svg` | 1 | Apollo research space: Conceptual graph illustrating optimization of models, roles, information, topology, reasoning, memory and execution policies. |
| `03_apollo_control_loop.svg` | 2 | Apollo control loop: Conceptual observe-decide-act-evaluate loop for worker, team or entire-network control. |
| `04_organization_graph.svg` | 5.1 | Organization graph: Who supervises whom. |
| `05_task_dependency_dag.svg` | 5.1 | Task dependency DAG: Which work depends on other work. |
| `06_communication_graph.svg` | 5.1 | Communication graph: Who exchanges information. |
| `07_evidence_graph.svg` | 5.1 | Evidence graph: Which claims depend on which evidence. |
| `08_solution_search_tree.svg` | 5.1 | Solution search tree: Which alternatives evolved from which candidates. |
| `09_authority_graph.svg` | 5.1 | Authority graph: Who can approve, interrupt or modify. |
| `10_delegation_and_evidence_reporting.svg` | 5.2 | Delegation and reporting: Gray solid lines represent delegation; teal dashed lines represent evidence publication. Original diagram preserves selected workers publishing directly to a scoped registry. |
| `11_model_allocation_top_heavy.svg` | 6.1 | Top-heavy: Frontier decision-maker; inexpensive teams. Purple = frontier inference; slate = free or inexpensive inference. |
| `12_model_allocation_distributed_expertise.svg` | 6.1 | Distributed expertise: Frontier specialists within inexpensive teams. Purple = frontier inference; slate = free or inexpensive inference. |
| `13_model_allocation_frontier_team_leads.svg` | 6.1 | Frontier team leads: Expensive local judgment; inexpensive workers. Purple = frontier inference; slate = free or inexpensive inference. |
| `14_model_allocation_entirely_inexpensive.svg` | 6.1 | Entirely inexpensive: Free-model collective with executable verification. Purple = frontier inference; slate = free or inexpensive inference. |
| `15_search_breadth_first.svg` | 8.2 | Breadth-first search: Investigate several alternatives at each depth. Conceptual illustration, not an algorithm trace. |
| `16_search_depth_first.svg` | 8.2 | Depth-first search: Follow one hypothesis deeply. Conceptual illustration, not an algorithm trace. |
| `17_search_beam.svg` | 8.2 | Beam search: Retain the strongest limited set. Conceptual illustration, not an algorithm trace. |
| `18_search_monte_carlo_tree.svg` | 8.2 | Monte Carlo tree search: Balance promising branches and uncertain alternatives. Conceptual illustration, not an algorithm trace. |
| `19_evolution_variation_and_selection.svg` | 9 | Evolution: Variation, selection and inheritance in competing configuration variants. |
| `20_topology_centralized.svg` | 10 | Centralized coordination: Conceptual centralized agent organization. |
| `21_topology_decentralized.svg` | 10 | Decentralized coordination: Conceptual peer network. |
| `22_topology_hybrid.svg` | 10 | Hybrid coordination: Conceptual hierarchy with peer coordination. |
| `23_quality_cost_pareto_frontier.svg` | 11.6 | Quality-cost optimization: Synthetic illustration, not Apollo benchmark results. Green = Pareto-efficient configurations; gray = inferior trade-offs. |
| `24_apollo_hq_floor_plan.svg` | 12 | Apollo HQ floor plan: Illustrative office concept with private discovery rooms, integration lab and observatory. Not an existing Apollo screenshot. |
| `25_execution_timeline.svg` | 12.1 | Execution timeline: Synthetic trace illustrating waits, active inference and interventions. Not measured execution time. |
