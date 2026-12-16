export interface Paper {
  id: string;
  title: string;
  authors: string[];
  year: number;
  venue: string;
  doi?: string;
  category: string;
  researchArea: string;
  tags: string[];
  abstract: string;
  summary: string;
  methodology: string;
  keyFindings: string[];
  limitations: string[];
  dataset: string;
  model: string;
  status:
    | 'Uploaded'
    | 'Extracting'
    | 'Extracted'
    | 'Embedding generation'
    | 'Indexed'
    | 'Summary generated'
    | 'Failed'
    | 'Embedding Ready'
    | 'Processing'
    | 'Analyzed';
  processingError?: string;
  processedHash?: string;
  citationsCount: number;
  pdfSize: string;
  addedAt: string;
  userId?: number;
  is_demo?: boolean;
  original_text?: string;
  cleaned_text?: string;
  sections?: PaperSection[];
  originalFilename?: string | null;
  sizeBytes?: number | null;
  pageCount?: number | null;
  uploadedAt?: string | null;
  contentHash?: string | null;
  fileType?: string | null;
  mimeType?: string | null;
  unitLabel?: string | null;
}

export interface DocumentUnit {
  unitIndex: number;
  section: string;
  heading: string;
  text: string;
  locationType: string;
  locationLabel: string;
  pageStart: number;
  pageEnd: number;
  notes?: string;
}

export interface DocumentTable {
  tableIndex?: number;
  sheetName?: string;
  section?: string;
  locationLabel: string;
  headers: string[];
  rows: string[][];
  totalRows?: number;
  colCount?: number;
}

export interface DocumentContentPreview {
  id: string;
  title: string;
  fileType: string;
  mimeType: string;
  unitLabel: string;
  pageCount: number;
  originalFilename?: string | null;
  originalText: string;
  cleanedText: string;
  units: DocumentUnit[];
  tables: DocumentTable[];
  structuredStats?: Record<string, unknown>;
  sections: PaperSection[];
}

export interface PaperSummary {
  summary: string;
  model: string;
  inputTokens: number;
  totalTokens: number;
  truncated: boolean;
}

export interface SummaryPageCitation {
  page: number;
  section: string;
  excerpt: string;
  locationLabel?: string;
  locationType?: string;
}

export interface StructuredSummaryField {
  content: string;
  citations: SummaryPageCitation[];
}

export interface StructuredPaperSummary {
  paperId: string;
  model: string;
  structured: {
    paperOverview: StructuredSummaryField;
    researchProblem: StructuredSummaryField;
    researchObjectives: StructuredSummaryField;
    methodology: StructuredSummaryField;
    dataset: StructuredSummaryField;
    algorithmsAndTechnologies: StructuredSummaryField;
    experimentalSetup: StructuredSummaryField;
    keyFindings: StructuredSummaryField;
    results: StructuredSummaryField;
    limitations: StructuredSummaryField;
    conclusion: StructuredSummaryField;
    futureScope: StructuredSummaryField;
  };
  evidence: {
    usedLlm: boolean;
    totalPages: number;
    totalChunks: number;
    chunksAnalyzed: number;
    verifiedMetrics: string[];
    unverifiedNumbers: string[];
    allNumbersVerified: boolean;
    detectedTitle?: string;
    detectedAuthors?: string[];
    fileType?: string;
    unitLabel?: string;
    fieldLabels?: Record<string, string>;
  };
  pageCount: number;
  chunkCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface ChatCitation {
  ref: number;
  paperId: string;
  paperTitle: string;
  section: string;
  pageStart: number;
  pageEnd: number;
  locationLabel?: string;
  locationType?: string;
  chunkId: string;
  excerpt: string;
}

export type ChatStatus = 'answered' | 'refused' | 'clarify' | 'no_papers' | 'insufficient_evidence';

export interface ChatReply {
  category: string;
  status: ChatStatus;
  answer: string;
  citations: ChatCitation[];
  evidence: {
    papersSearched: { id: string; title: string }[];
    papersUnavailable: { id: string; title: string; reason: string }[];
    paperSetTruncated?: boolean;
  };
  model: string | null;
}

export interface MentorMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  reply?: ChatReply;
}

export interface PaperSection {
  id: string;
  paper_id: string;
  section_type: string;
  heading: string;
  content: string;
  page_start: number;
  page_end: number;
}

export interface ReviewSection {
  id: string;
  title: string;
  content: string;
  evidenceRole?: 'author_documented' | 'model_synthesis';
}

export interface ReviewReference {
  citationId: string;
  text: string;
  paperId?: string;
  title?: string;
  authors?: string;
  year?: number;
}

export interface LiteratureReview {
  id: string;
  title: string;
  abstract: string;
  topic: string;
  reviewStyle: 'IEEE' | 'APA 7th' | 'Nature' | 'ACM' | 'Harvard';
  length: 'Brief' | 'Medium' | 'Comprehensive';
  focusAreas: string[];
  paperCount: number;
  paperIds: string[];
  generatedAt: string;
  sections: ReviewSection[];
  references: ReviewReference[];
  researchGapsSummary: string[];
}

export interface UploadResult {
  id: string;
  name: string;
  fileType?: string;
  unitLabel?: string;
  status: 'uploaded' | 'duplicate' | 'error';
  size?: string;
  pages?: number | null;
  paperId?: string;
  title?: string;
  paper?: Paper;
  recovered?: boolean;
  fileVerified?: boolean;
  error?: string;
}

export interface RecentActivityItem {
  kind: 'paper' | 'summary' | 'review' | 'comparison';
  id: string;
  label: string;
  status: string;
  ts: string;
}

export interface LibraryStats {
  personalPapers: number;
  demoPapers: number;
  processedPapers?: number;
  summariesGenerated?: number;
  reviewsCreated?: number;
  comparisonsCreated?: number;
  recentActivity?: RecentActivityItem[];
}

export interface AnalyzeResult {
  paper_id: string;
  title: string;
  abstract: string;
  status: string;
}

export interface OutputQualityFlags {
  repeated_phrases: boolean;
  citation_spam: boolean;
  unsupported_citations: boolean;
  truncated: boolean;
  warnings: string[];
}

export interface GenerateReviewResponse {
  related_work: string;
  model: string;
  tokens_requested: number;
  quality: OutputQualityFlags;
  disclaimer: string;
  citation_map: Record<string, { paper_id: string; title?: string }>;
  grounding: {
    removed_sentence_count: number;
    pov_fixes_applied: boolean;
    insufficient_evidence: boolean;
  };
}

export interface ModelStatus {
  model_available: boolean;
  adapter_path: string;
  load_error: string | null;
}

export interface GeneralReviewResult {
  reportType: 'single_paper_draft' | 'multi_paper_synthesis';
  isSinglePaper: boolean;
  title: string;
  topic: string;
  instructions: string;
  paperCount: number;
  sections: ReviewSection[];
  references: ReviewReference[];
  verification: {
    allCitationsValid: boolean;
    citedIndices: number[];
    citationMap: Record<string, { paperId: string; title: string }>;
    ungroundedClaims?: string[];
    allNumbersVerified?: boolean;
    unverifiedNumbers?: string[];
  };
  telemetry?: {
    stageTimingsMs?: Record<string, number>;
    tokenUsage?: {
      qwenCalls?: number;
      inputTokens?: number;
      outputTokens?: number;
      durationMs?: number;
      tokensPerSec?: number;
    };
  };
}

export interface ReviewJob {
  id: string;
  mode: string;
  title?: string;
  topic: string;
  instructions: string;
  paperIds: string[];
  status: 'queued' | 'processing' | 'running' | 'completed' | 'failed' | 'cancelled';
  progress: number;
  stage: string;
  result: GeneralReviewResult | null;
  citations: Record<string, unknown>[];
  error: string | null;
  modelVersion: string;
  createdAt: string;
  completedAt?: string | null;
  updatedAt: string;
}

export interface ComparisonMatrixRow {
  key: string;
  label: string;
  values: Record<string, string>;
}

export interface RankedPaperBreakdown {
  criterion: string;
  weightPct: number;
  score: number;
  weightedContribution: number;
  assessmentType: 'evidence_metric' | 'qualitative_assessment' | string;
  justification: string;
  page?: number | null;
}

export interface RankedPaper {
  paperId: string;
  refIndex: number;
  title: string;
  lifecycleStage?: string;
  rank: number;
  overallScore: number;
  evidenceScore?: number;
  qualitativeScore?: number;
  criteriaScores: Record<string, number>;
  breakdown?: RankedPaperBreakdown[];
  formulaSummary?: string;
  reasoning: string;
}

export interface ComparisonBibliographicEntry {
  title: string;
  authors: string[];
  authorsDisplay: string;
  year: number | null;
  yearDisplay: string;
  venue: string;
  doi: string;
  arxivId: string;
  publicationStatus: string;
}

export interface ComparisonResult {
  objective: string;
  criteria: string[];
  papers: {
    paperId: string;
    refIndex: number;
    title: string;
    year?: number | null;
    yearDisplay?: string;
    authors: string[];
    authorsDisplay?: string;
    venue?: string;
    doi?: string;
    arxivId?: string;
    publicationStatus?: string;
    lifecycleStage?: string;
  }[];
  bibliographic?: ComparisonBibliographicEntry[];
  comparability?: {
    sharedDomain: string;
    lifecycleStages?: string[];
    heterogeneityLevel: string;
    heterogeneityWarning: string;
    fairComparisonDimensions: string[];
    nonComparableDimensions: string[];
    pairwiseNotes: string[];
  };
  comparativeSynthesis?: string;
  comparisonMatrix: ComparisonMatrixRow[];
  paperAnalyses: Record<string, string | number>[];
  ranking: {
    sufficientEvidence: boolean;
    rankingSkipped?: boolean;
    clarificationRequired?: boolean;
    clarificationPrompt?: string;
    suggestedCriteria?: string[];
    overallContributionWeights?: Record<string, number>;
    criteriaWeights?: { criterion: string; weight: number; assessmentType: string }[];
    scoringMethodology?: string;
    insufficientReason: string;
    metricComparabilityWarning: string;
    distinctions: {
      bestReportedPerformance?: string;
      strongestMethodology?: string;
      mostRelevantResearch?: string;
      mostComprehensiveDataset?: string;
      mostReproducibleApproach?: string;
    };
    rankedPapers: RankedPaper[];
  };
  researchGapAnalysis: {
    authorReportedLimitations: {
      paperId: string;
      paperTitle: string;
      refIndex: number;
      limitation: string;
      page?: number | null;
      sourceType: string;
    }[];
    explicitFutureWork?: {
      paperId: string;
      paperTitle: string;
      refIndex: number;
      statement: string;
      page?: number | null;
      sourceType: string;
    }[];
    crossPaperContradictions?: string[];
    inferredHypotheses?: {
      limitation: string;
      label?: string;
      rationale: string;
      affectedRefs: number[];
      sourceType: string;
    }[];
    inferredLimitations: {
      limitation: string;
      label?: string;
      rationale: string;
      affectedRefs: number[];
      sourceType: string;
    }[];
    commonLimitations: string[];
    conflictingResults: string[];
    underexploredAreas: string[];
    futureDirections: string[];
  };
  references: ReviewReference[];
}

export interface ComparisonJob {
  id: string;
  title?: string;
  objective: string;
  criteria: string[];
  paperIds: string[];
  status: 'queued' | 'processing' | 'running' | 'completed' | 'failed' | 'cancelled';
  progress: number;
  stage: string;
  result: ComparisonResult | null;
  citations: Record<string, unknown>[];
  error: string | null;
  modelVersion: string;
  createdAt: string;
  completedAt?: string | null;
  updatedAt: string;
}

export interface GapReportJob {
  id: string;
  title: string;
  objective: string;
  paperIds: string[];
  status: 'queued' | 'processing' | 'completed' | 'failed' | 'cancelled';
  stage: string;
  result: ResearchGapsAggregate | null;
  error: string | null;
  modelVersion: string;
  sourceSignature?: string;
  createdAt: string;
  completedAt?: string | null;
  updatedAt: string;
}

export interface StudioHistoryItem {
  id: string;
  kind: 'review' | 'comparison' | 'gaps';
  title: string;
  subtitle: string;
  instructions: string;
  paperIds: string[];
  paperTitles: string[];
  status: 'queued' | 'processing' | 'running' | 'completed' | 'failed' | 'cancelled';
  stage: string;
  modelVersion: string;
  createdAt: string;
  completedAt?: string | null;
  error?: string | null;
}

export interface GuestSummaryPayload {
  paperId: string;
  paperTitle: string;
  fileType?: string;
  unitLabel?: string;
  fieldLabels?: Record<string, string>;
  authors: string[];
  modelVersion: string;
  structured: StructuredPaperSummary['structured'];
  evidence: StructuredPaperSummary['evidence'];
  pageCount: number;
  chunkCount: number;
  generatedAt: string;
}

export interface GuestSessionState {
  sessionId: string;
  status: 'initialized' | 'uploaded' | 'summarizing' | 'completed';
  allowanceConsumed: boolean;
  remainingSummaries: number;
  hasUploadedFile: boolean;
  paper: {
    filename: string;
    title: string;
    fileType?: string;
    authors: string[];
    pageCount: number;
    sizeBytes: number;
  } | null;
  summary: GuestSummaryPayload | null;
  migrated: boolean;
  migratedPaperId: string | null;
  expiresAt: string;
  guestToken?: string;
}

export interface AuthUserProfile {
  id: number;
  firebase_uid: string;
  name: string;
  email: string;
  username: string;
  profile_picture: string;
}

export interface ChatSessionSummary {
  id: string;
  title: string;
  paperIds: string[];
  messageCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface ChatSession {
  id: string;
  title: string;
  paperIds: string[];
  createdAt: string;
  updatedAt: string;
  messages: {
    id: string;
    role: 'user' | 'assistant';
    content: string;
    reply?: ChatReply | null;
    createdAt: string;
  }[];
}

export interface AdminDiagnostics {
  models: {
    qwen: { baseModel: string; available: boolean; loaded: boolean; loadError: string | null };
    loraAdapter: { configured: boolean; weightsPresent: boolean };
    minilm: { backend: string; modelName: string; loaded: boolean };
    gemini: { configured: boolean; primaryModel: string; fallbackModel: string | null };
  };
  runtime: {
    uptimeSeconds: number;
    initTimesMs: Record<string, number>;
    latencies: Record<string, { count: number; avgMs: number; lastMs: number; minMs: number; maxMs: number }>;
  };
  system: {
    platform: string;
    pythonVersion: string;
    cpuCount: number;
    cpuPercent: number | null;
    ramTotalMb: number | null;
    ramUsedMb: number | null;
    ramPercent: number | null;
    gpuAvailable: boolean;
    gpuName: string | null;
    gpuMemoryAllocatedMb: number | null;
  };
  database: {
    counts: Record<string, number>;
    recentBackups: { filename: string; sizeBytes: number }[];
  };
  failedJobs: {
    reviewJobs: Record<string, unknown>[];
    comparisonJobs: Record<string, unknown>[];
    gapReports: Record<string, unknown>[];
    failedPapers: Record<string, unknown>[];
  };
}

export interface ResearchGapCategorizedItem {
  paperId?: string;
  paperTitle?: string;
  source?: string;
  rationale?: string;
  text: string;
  citations?: SummaryPageCitation[];
  sourceType: string;
}

export interface ResearchGapsAggregate {
  totalPapers: number;
  summarizedPapers: number;
  completedComparisons: number;
  completedReviews: number;
  documentedLimitations: {
    paperId: string;
    paperTitle: string;
    text: string;
    citations: SummaryPageCitation[];
    sourceType: string;
  }[];
  inferredGaps: {
    jobId: string;
    objective: string;
    limitation: string;
    rationale: string;
    sourceType: string;
  }[];
  conflictingResults: string[];
  futureDirections: {
    paperId: string;
    paperTitle: string;
    text: string;
    citations: SummaryPageCitation[];
  }[];
  commonLimitations?: ResearchGapCategorizedItem[];
  datasetLimitations?: ResearchGapCategorizedItem[];
  methodologicalGaps?: ResearchGapCategorizedItem[];
  missingExperiments?: ResearchGapCategorizedItem[];
  synthesizedOverview?: {
    synthesis: string;
    modelVersion: string;
    sourceSignature?: string;
    updatedAt: string;
  } | null;
  synthesisStale?: boolean;
  sourceSignature?: string;
}

export interface HealthStatus {
  status: string;
  service: string;
  version: string;
  features: {
    researchMentor: {
      geminiKeyConfigured: boolean;
      modelConfigured: boolean;
      fallbackModelConfigured: boolean;
      embeddingBackend: string;
    };
    qwenEngine?: {
      modelAvailable: boolean;
      modelLoaded: boolean;
      adapterConfigured: boolean;
    };
    summarizer: { modelInstalled: boolean };
    persistentStorage: boolean;
    corsRestricted: boolean;
  };
}

// Legacy mock UI types preserved so unused components stay type-safe
export interface PaperComparisonRow {
  paperId: string;
  paperTitle: string;
  authors: string;
  year: number;
  method: string;
  dataset: string;
  model: string;
  mainFinding: string;
  limitations: string;
  performanceMetric: string;
}

export interface ResearchGap {
  id: string;
  title: string;
  frequency: 'High-frequency observation' | 'Medium-frequency observation' | 'Emerging research gap';
  frequencyCount: number;
  category: 'Methodology' | 'Evaluation' | 'Datasets' | 'Interpretability' | 'Scalability';
  description: string;
  whyThisIsAGap: string;
  evidence: string;
  potentialDirection: string;
  possibleThesisQuestion: string;
  affectedPapers: string[];
  opportunityScore: number;
  feasibilityScore: number;
  potentialImpact: 'High' | 'Medium' | 'Transformative';
  recommendedQuestions: string[];
}

export interface CitationItem {
  id: string;
  citationLabel: string;
  paperId: string;
  paperTitle: string;
  page: number;
  excerpt: string;
  confidence?: string;
}

export interface ChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  timestamp: string;
  text: string;
  citations?: CitationItem[];
  suggestedFollowUps?: string[];
}
