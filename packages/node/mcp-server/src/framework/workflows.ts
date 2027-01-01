/**
 * HUMMBL Guided Workflow Templates
 * Multi-turn problem-solving workflows using mental models
 * Phase 2 Implementation
 */

import type { WorkflowTemplate } from "../types/domain.js";

/**
 * Root Cause Analysis Workflow
 * Use when: Problem occurred, need to understand why
 * Transformation sequence: P → IN → DE → SY
 */
export const ROOT_CAUSE_ANALYSIS: WorkflowTemplate = {
  name: "root_cause_analysis",
  displayName: "Root Cause Analysis",
  description:
    "Systematically investigate problems to find root causes, not just symptoms. Uses Perspective, Inversion, Decomposition, and Systems transformations.",
  problemTypes: [
    "Production failure or incident",
    "Recurring problem without clear cause",
    "System breakdown or degradation",
    "Quality issues or defects",
    "Process failures",
  ],
  estimatedDuration: "20-30 minutes",
  steps: [
    {
      stepNumber: 1,
      transformation: "P",
      models: ["P1", "P2", "P15"],
      guidance:
        "Frame the problem clearly from multiple perspectives. Strip away assumptions and identify all stakeholders affected.",
      questions: [
        "What are the foundational facts we know for certain? (P1: First Principles Framing)",
        "Who is affected by this problem and how? (P2: Stakeholder Mapping)",
        "What assumptions are we making about the problem? (P15: Assumption Surfacing)",
        "How would different stakeholders describe this problem?",
      ],
      expectedOutput:
        "Clear problem statement with facts separated from assumptions, list of affected stakeholders, and multiple framings of the issue.",
    },
    {
      stepNumber: 2,
      transformation: "IN",
      models: ["IN2", "IN7", "IN5"],
      guidance:
        "Assume the problem already happened and work backward. Test boundaries and examine what's absent.",
      questions: [
        "If we did a premortem 6 months ago, what would we have predicted would fail? (IN2: Premortem Analysis)",
        "At what point does the system break? What are the edge cases? (IN7: Boundary Testing)",
        "What is conspicuously absent that should be present? (IN5: Negative Space Framing)",
        "What didn't happen that we expected to happen?",
      ],
      expectedOutput:
        "List of potential failure modes, identified edge cases, gaps or absences that contributed to the problem.",
    },
    {
      stepNumber: 3,
      transformation: "DE",
      models: ["DE1", "DE2", "DE6"],
      guidance:
        "Trace causes, separate contributing factors, and classify the failure to identify its root cause.",
      questions: [
        "Why did the failure occur, and what deeper cause explains each answer? (DE1: Root Cause Analysis (5 Whys))",
        "Which factors multiply together to produce this failure, and how much does each one contribute? (DE2: Factorization)",
        "How can we classify the failure by shared properties to distinguish it from similar incidents? (DE6: Taxonomy/Classification)",
        "If we isolate each component, which one reproduces the failure?",
      ],
      expectedOutput:
        "A traced root cause, separate contributing factors, and a classification that distinguishes this failure from similar incidents.",
    },
    {
      stepNumber: 4,
      transformation: "SY",
      models: ["SY1", "SY5", "SY10"],
      guidance:
        "Identify leverage points and recurring system patterns, then map causal loops to design systemic fixes.",
      questions: [
        "Where could a small intervention have a disproportionate effect on preventing this failure? (SY1: Leverage Points)",
        "Which recurring system pattern helps explain this failure? (SY5: Systems Archetypes)",
        "Which causal loops reinforce or balance the conditions behind this failure? (SY10: Causal Loop Diagrams)",
        "How do we prevent this class of problems, not just this instance?",
      ],
      expectedOutput:
        "Leverage points for prevention, a recurring system pattern, and a causal loop diagram guiding systemic improvements.",
    },
  ],
};

/**
 * Strategy Design Workflow
 * Use when: Creating a strategy, planning a major initiative
 * Transformation sequence: P → CO → SY → RE
 */
export const STRATEGY_DESIGN: WorkflowTemplate = {
  name: "strategy_design",
  displayName: "Strategy Design",
  description:
    "Design comprehensive strategies by framing the problem, combining elements creatively, and understanding system dynamics.",
  problemTypes: [
    "Building a product strategy",
    "Organizational transformation",
    "Market entry planning",
    "Long-term business planning",
    "Innovation initiatives",
  ],
  estimatedDuration: "30-45 minutes",
  steps: [
    {
      stepNumber: 1,
      transformation: "P",
      models: ["P4", "P7", "P12"],
      guidance:
        "View the strategic landscape from multiple angles. Understand past trends, present state, and future implications.",
      questions: [
        "What lens should we use - customer, competitor, technology, regulatory? (P4: Lens Shifting)",
        "How does this look from different stakeholder perspectives? (P7: Perspective Switching)",
        "What historical patterns led here? Where might this trend in the future? (P12: Temporal Framing)",
        "What invariants remain true across all perspectives?",
      ],
      expectedOutput:
        "Multi-perspective understanding of the strategic landscape, historical context, future trajectories identified.",
    },
    {
      stepNumber: 2,
      transformation: "CO",
      models: ["CO2", "CO4", "CO5"],
      guidance:
        "Group related strategic elements, synthesize insights from different disciplines, and examine what emerges from their interactions.",
      questions: [
        "Which related strategic elements can we group into meaningful options? (CO2: Chunking)",
        "What insights from different disciplines can we combine into a strategy? (CO4: Interdisciplinary Synthesis)",
        "What higher-order behavior could emerge when these strategic elements interact? (CO5: Emergence)",
        "What if we combined our strengths in unexpected ways?",
      ],
      expectedOutput:
        "3-5 strategic options generated, each combining distinct elements, with clear differentiation rationale.",
    },
    {
      stepNumber: 3,
      transformation: "SY",
      models: ["SY2", "SY3", "SY19"],
      guidance:
        "Evaluate strategies by defining system boundaries, distinguishing stocks from flows, and choosing a suitable analytical framework.",
      questions: [
        "What is inside the strategy's scope, and what remains outside it? (SY2: System Boundaries)",
        "Which resources accumulate, and which rates increase or deplete them? (SY3: Stocks & Flows)",
        "Which analytical framework best fits this strategy's characteristics? (SY19: Meta-Model Selection)",
        "What second-order and third-order effects might occur?",
      ],
      expectedOutput:
        "Selected strategy with explicit boundaries, key stocks and flows identified, and a suitable framework for evaluating it.",
    },
    {
      stepNumber: 4,
      transformation: "RE",
      models: ["RE1", "RE4", "RE8"],
      guidance:
        "Plan small iterative improvements, communicate them through nested narratives, and bootstrap execution from available resources.",
      questions: [
        "What small, frequent improvements can we make as we execute? (RE1: Recursive Improvement (Kaizen))",
        "How can we nest team-level stories within the overall strategy to explain its execution? (RE4: Nested Narratives)",
        "What can we build with current resources that enables the next capability? (RE8: Bootstrapping)",
        "What learning loops ensure we adapt as we execute?",
      ],
      expectedOutput:
        "An execution plan with small improvements, nested narratives connecting teams to the strategy, and a sequence of bootstrapped capabilities.",
    },
  ],
};

/**
 * Decision Making Workflow
 * Use when: Facing a difficult decision with high stakes
 * Transformation sequence: P → IN → SY → RE
 */
export const DECISION_MAKING: WorkflowTemplate = {
  name: "decision_making",
  displayName: "Decision Making",
  description:
    "Frame decisions, stress-test assumptions, map stocks, flows and feedback, define decision rights, and plan execution across scales with self-monitoring and compounding gains.",
  problemTypes: [
    "Critical business decisions",
    "Technology choices (build vs. buy)",
    "Hiring decisions",
    "Strategic pivots",
    "Resource allocation",
  ],
  estimatedDuration: "15-25 minutes",
  steps: [
    {
      stepNumber: 1,
      transformation: "P",
      models: ["P1", "P6", "P17"],
      guidance:
        "Frame the decision clearly. What are we really deciding? What's the reference frame?",
      questions: [
        "What is the core decision, stripped of ancillary concerns? (P1: First Principles Framing)",
        "From whose point of view are we making this decision? (P6: Point-of-View Anchoring)",
        "How does reframing change the decision space? (P17: Frame Control & Reframing)",
        "What decision are we NOT making? (Boundary the decision)",
      ],
      expectedOutput:
        "Crystal clear decision statement, explicit point of view, boundaries defined (what's in scope, what's not).",
    },
    {
      stepNumber: 2,
      transformation: "IN",
      models: ["IN2", "IN4", "IN6"],
      guidance:
        "Stress-test the decision. Assume we're wrong and work backward. Argue the opposite position.",
      questions: [
        "If this decision fails spectacularly, what went wrong? (IN2: Premortem Analysis)",
        "What's the strongest argument AGAINST our preferred option? (IN4: Contra-Logic)",
        "If our conclusion were false, would that lead to a logical contradiction? (IN6: Inverse/Proof by Contradiction)",
        "What assumptions, if wrong, invalidate this decision?",
      ],
      expectedOutput:
        "Identified failure modes, strongest counterarguments documented, assumptions that must hold true for success.",
    },
    {
      stepNumber: 3,
      transformation: "SY",
      models: ["SY3", "SY6", "SY11"],
      guidance:
        "Model the decision's stocks and flows, map its feedback structure, and define decision rights and accountability.",
      questions: [
        "Which quantities accumulate, and how will this decision change their inflows and outflows? (SY3: Stocks & Flows)",
        "Which feedback loops could amplify or counteract this decision's effects? (SY6: Feedback Structure Mapping)",
        "Who has decision rights, who is accountable, and how will coordination work? (SY11: Governance Patterns)",
        "What information would change our decision?",
      ],
      expectedOutput:
        "Key stocks and flows identified, feedback loops mapped, and decision rights, accountability, and coordination defined.",
    },
    {
      stepNumber: 4,
      transformation: "RE",
      models: ["RE5", "RE7", "RE10"],
      guidance:
        "Plan execution across scales, build mechanisms that monitor and adjust themselves, and identify opportunities for compounding gains.",
      questions: [
        "Which execution patterns repeat at individual, team, and organizational scales? (RE5: Fractal Reasoning)",
        "How can the execution process monitor, measure, and modify itself? (RE7: Self-Referential Logic)",
        "How can gains from each cycle strengthen subsequent cycles? (RE10: Compounding Cycles)",
        "If we could only undo this decision at specific gates, when are they?",
      ],
      expectedOutput:
        "An execution plan with patterns across scales, mechanisms for self-monitoring and adjustment, and cycles that compound useful gains.",
    },
  ],
};

/**
 * All available workflow templates
 */
export const WORKFLOW_TEMPLATES: Record<string, WorkflowTemplate> = {
  root_cause_analysis: ROOT_CAUSE_ANALYSIS,
  strategy_design: STRATEGY_DESIGN,
  decision_making: DECISION_MAKING,
};

/**
 * Get a workflow template by name
 */
export function getWorkflowTemplate(name: string): WorkflowTemplate | null {
  return WORKFLOW_TEMPLATES[name] || null;
}

/**
 * List all available workflows
 */
export function listWorkflows(): WorkflowTemplate[] {
  return Object.values(WORKFLOW_TEMPLATES);
}

/**
 * Find workflows by problem type keyword
 */
export function findWorkflowsByProblem(query: string): WorkflowTemplate[] {
  const lowerQuery = query.toLowerCase();
  return listWorkflows().filter((wf) =>
    wf.problemTypes.some((pt) => pt.toLowerCase().includes(lowerQuery))
  );
}
