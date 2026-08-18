const RESEARCH_DEPTH_CONFIG = {
  1: { maxSubQuestions: 3, sourcesPerQuestion: 2, maxSynthesisLength: 500 },
  2: { maxSubQuestions: 5, sourcesPerQuestion: 3, maxSynthesisLength: 1000 },
  3: { maxSubQuestions: 8, sourcesPerQuestion: 4, maxSynthesisLength: 2000 },
};

function decomposeTopic(question: string): { subQuestions: string[]; keyTerms: string[]; researchAreas: string[] } {
  const words = question.toLowerCase().split(/\s+/);
  const stopWords = new Set(["what", "how", "why", "when", "where", "who", "which", "is", "are", "the", "a", "an", "in", "on", "at", "to", "for", "of", "with", "by", "about", "as", "into", "through", "during", "before", "after", "can", "could", "should", "would", "do", "does", "did", "will", "may", "might", "shall"]);

  const keyTerms = words.filter(w => !stopWords.has(w) && w.length > 2);
  const subQuestions: string[] = [];
  const researchAreas: string[] = [];

  if (keyTerms.length >= 2) {
    subQuestions.push(`What is the definition and scope of ${keyTerms[0]}?`);
    subQuestions.push(`How does ${keyTerms[0]} relate to ${keyTerms.slice(1).join(" and ")}?`);
    subQuestions.push(`What are the current developments in ${keyTerms.join(" ")}?`);
    subQuestions.push(`What are the challenges and limitations of ${keyTerms[0]}?`);
    if (keyTerms.length >= 3) {
      subQuestions.push(`What are best practices for ${keyTerms.slice(0, 2).join(" ")}?`);
    }
  } else if (keyTerms.length === 1) {
    subQuestions.push(`What is ${keyTerms[0]} and why is it important?`);
    subQuestions.push(`What are the key concepts in ${keyTerms[0]}?`);
    subQuestions.push(`What are the latest trends in ${keyTerms[0]}?`);
  } else {
    subQuestions.push(`What are the main aspects of this topic?`);
    subQuestions.push(`What background knowledge is needed?`);
  }

  for (const term of keyTerms.slice(0, 3)) {
    researchAreas.push(term);
  }

  return { subQuestions: subQuestions.slice(0, 5), keyTerms, researchAreas };
}

function evaluateSourceCredibility(url: string, content: string): { score: number; factors: string[] } {
  let score = 50;
  const factors: string[] = [];

  const highAuthority = ["arxiv.org", "nature.com", "science.org", "ieee.org", "acm.org", "gov", "edu", "github.com"];
  const medAuthority = ["wikipedia.org", "stackoverflow.com", "medium.com", "dev.to"];
  const lowAuthority = ["reddit.com", "quora.com", "yahoo.com", "answers.com"];

  if (highAuthority.some(d => url.includes(d))) {
    score += 30;
    factors.push("High-authority domain");
  } else if (medAuthority.some(d => url.includes(d))) {
    score += 15;
    factors.push("Medium-authority domain");
  } else if (lowAuthority.some(d => url.includes(d))) {
    score -= 20;
    factors.push("Low-authority domain");
  }

  const citations = (content.match(/\[\d+\]/g) || []).length;
  if (citations > 5) {
    score += 15;
    factors.push(`${citations} citations detected`);
  } else if (citations > 0) {
    score += 5;
    factors.push(`${citations} citation(s) detected`);
  }

  const technicalTerms = content.match(/\b(api|algorithm|implementation|methodology|empirical|theoretical|framework|paradigm|architecture)\b/gi) || [];
  if (technicalTerms.length > 3) {
    score += 10;
    factors.push("Technical depth detected");
  }

  const hedging = content.match(/\b(might|could|possibly|perhaps|some evidence|suggests|appears to)\b/gi) || [];
  if (hedging.length > 3) {
    score -= 5;
    factors.push("Heavy hedging - may lack definitive evidence");
  }

  const length = content.length;
  if (length > 5000) {
    score += 5;
    factors.push("Comprehensive content");
  } else if (length < 200) {
    score -= 10;
    factors.push("Very short content");
  }

  return { score: Math.max(0, Math.min(100, score)), factors };
}

function synthesizeAnswers(
  subQuestions: string[],
  sources: { question: string; answers: { url: string; content: string; credibility: number }[] }[]
): { synthesis: string; keyFindings: string[]; conflictingInfo: string[] } {
  const findings: string[] = [];
  const conflicts: string[] = [];

  for (const sourceGroup of sources) {
    const bestSource = sourceGroup.answers.sort((a, b) => b.credibility - a.credibility)[0];
    if (bestSource) {
      const content = bestSource.content.slice(0, 500);
      findings.push(`Regarding "${sourceGroup.question}": ${content}`);
    }

    if (sourceGroup.answers.length >= 2) {
      const contents = sourceGroup.answers.map(a => a.content.slice(0, 200));
      if (contents[0] !== contents[1]) {
        conflicts.push(`Different perspectives on "${sourceGroup.question}" - sources disagree on details`);
      }
    }
  }

  const synthesis = findings.length > 0
    ? findings.join("\n\n")
    : "Insufficient data to synthesize a comprehensive answer.";

  return { synthesis, keyFindings: findings.map(f => f.slice(0, 100)), conflictingInfo: conflicts };
}

function trackCitations(sources: { url: string; content: string; credibility: number }[]): { citationList: string[]; bibliography: string } {
  const uniqueSources = new Map<string, { url: string; credibility: number }>();

  for (const source of sources) {
    const hostname = source.url.replace(/^https?:\/\//, "").split("/")[0];
    if (!uniqueSources.has(hostname)) {
      uniqueSources.set(hostname, { url: source.url, credibility: source.credibility });
    }
  }

  const citationList: string[] = [];
  let idx = 1;
  for (const [hostname, data] of uniqueSources) {
    citationList.push(`[${idx}] ${data.url} (credibility: ${data.credibility}/100)`);
    idx++;
  }

  const bibliography = citationList.join("\n");
  return { citationList, bibliography };
}

export async function processItem(input: string, params: any = {}): Promise<any> {
  let question = "";
  let depth = 2;

  try {
    const parsed = JSON.parse(input);
    question = parsed.question || parsed.topic || parsed.query || "";
    depth = Number(parsed.depth) || depth;
  } catch {
    question = input;
  }

  if (!question) {
    return {
      status: "completed", input, error: "No research question provided",
      researchPlan: null, sources: [], synthesis: "", citations: [],
    };
  }

  const { subQuestions, keyTerms, researchAreas } = decomposeTopic(question);
  const config = RESEARCH_DEPTH_CONFIG[depth as keyof typeof RESEARCH_DEPTH_CONFIG] || RESEARCH_DEPTH_CONFIG[2];

  const limitedQuestions = subQuestions.slice(0, config.maxSubQuestions);

  const simulatedSources = (params.sources || []).map((s: any) => ({
    url: s.url || "",
    content: s.content || s.text || "",
    credibility: evaluateSourceCredibility(s.url || "", s.content || "").score,
  }));

  const sourceGroups = limitedQuestions.map(q => ({
    question: q,
    answers: simulatedSources.slice(0, config.sourcesPerQuestion).map(s => ({
      url: s.url,
      content: s.content.slice(0, config.maxSynthesisLength),
      credibility: s.credibility,
    })),
  }));

  const { synthesis, keyFindings, conflictingInfo } = synthesizeAnswers(limitedQuestions, sourceGroups);
  const { citationList, bibliography } = trackCitations(simulatedSources);

  return {
    status: "completed", input,
    researchPlan: {
      question,
      depth,
      subQuestions: limitedQuestions,
      keyTerms,
      researchAreas,
    },
    sources: simulatedSources.map(s => ({
      url: s.url,
      credibility: s.credibility,
    })),
    synthesis,
    keyFindings,
    conflictingInfo,
    citations: citationList,
    bibliography,
    timestamp: new Date().toISOString(),
  };
}
