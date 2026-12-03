export const stages = ['Saved', 'Review', 'Ready', 'Applied', 'Interview', 'Offer', 'Closed'];
export const blockers = ['None', 'Employer sign-in', 'Verification code', 'Employer question', 'Missing information'];

export function nextStep(job) {
  if (!['Saved', 'Review', 'Ready'].includes(job.stage)) return null;
  if (job.blocker && blockers.slice(1).includes(job.blocker)) {
    return { label: job.blocker, detail: 'Resolve this on the employer’s site or update the role details.', priority: 0 };
  }
  if (job.referralFallbackAt) {
    return { label: 'Referral follow-up unanswered', detail: 'Open the employer posting and review a direct application.', priority: 0 };
  }
  if (job.stage === 'Ready') {
    return { label: 'Apply on the employer’s site', detail: 'Record the submission after the employer confirms it.', priority: 1 };
  }
  if (job.stage === 'Review' && job.kit) {
    return { label: 'Review application kit', detail: 'Check the drafts and mark the application ready.', priority: 2 };
  }
  return { label: 'Prepare application kit', detail: 'Draft résumé highlights, a cover note, and a referral message.', priority: 3 };
}

export function jobActivity(job) {
  const event = (kind, label, at) => ({ kind, label, at, job });
  const activity = (job.history || [])
    .filter(({ stage, at }) => stage !== 'Applied' || at !== job.appliedAt)
    .map(({ stage, at }) => event('Stage', 'Moved to ' + stage, at));
  if (job.appliedAt) activity.push(event('Applications', 'Submission recorded', job.appliedAt));
  if (job.outreachAt) activity.push(event('Referrals', 'Referral marked sent', job.outreachAt));
  return activity.sort((a, b) => b.at.localeCompare(a.at));
}

const vocabulary = [
  'AWS', 'Azure', 'GCP', 'Terraform', 'Ansible', 'Kubernetes', 'Docker', 'Jenkins',
  'GitHub Actions', 'GitLab CI', 'Prometheus', 'Grafana', 'CloudWatch', 'Python',
  'Bash', 'Linux', 'EKS', 'ECS', 'Helm', 'Argo CD', 'Datadog', 'Go', 'Java', 'React',
  'TypeScript', 'SQL', 'PostgreSQL', 'Redis', 'CI/CD', 'Networking', 'OpenTelemetry',
  'Pulumi', 'CDK', 'CloudFormation', 'Splunk', 'ServiceNow', 'Security', 'Incident response'
];

export const defaultProfile = {
  name: '', roles: 'DevOps Engineer, SRE, Cloud Engineer',
  locations: 'India, Chennai', mode: 'Any', skills: '', resume: '', portfolio: '',
  employment: 'Any', currentPay: '', expectedPay: '', noticePeriod: '', workAuthorization: '', outreachTone: 'Direct'
};

export const sampleProfile = {
  ...defaultProfile, name: 'Demo candidate',
  skills: 'AWS, Terraform, Kubernetes, Docker, Jenkins, GitHub Actions, Prometheus, Grafana, Python, Linux, ECS, Helm, CI/CD',
  resume: 'DevOps Engineer\nBuilt CI/CD pipelines using Jenkins and GitHub Actions.\nDeployed Docker workloads to AWS ECS and Kubernetes.\nManaged infrastructure with Terraform and monitored services using Prometheus and Grafana.'
};

function demo(id, title, company, location, mode, skills, description) {
  return { id, title, company, location, mode, skills, description, source: 'Demo', url: '' };
}

export const demoJobs = [
  demo('demo-1', 'AWS DevOps Engineer', 'Harbor Compute', 'India', 'Remote', ['AWS', 'Terraform', 'Docker', 'ECS', 'GitHub Actions'], 'Own deployment pipelines and AWS infrastructure for a cloud platform. Maintain Terraform modules and deploy containerized services to ECS.'),
  demo('demo-2', 'Site Reliability Engineer', 'Monsoon Systems', 'Chennai, India', 'Hybrid', ['Kubernetes', 'Prometheus', 'Grafana', 'Python', 'Incident response'], 'Operate Kubernetes services, improve alerts and lead incident reviews. Build practical automation and service-level dashboards.'),
  demo('demo-3', 'Cloud Platform Engineer', 'Copperline Cloud', 'India', 'Remote', ['AWS', 'Terraform', 'EKS', 'Helm', 'Argo CD'], 'Build internal developer tooling for teams deploying to AWS. Standardize Helm deployments and maintain GitOps workflows with Argo CD.'),
  demo('demo-4', 'DevOps Engineer', 'Tandem Works', 'Chennai, India', 'Onsite', ['Linux', 'Jenkins', 'Ansible', 'Docker', 'CI/CD'], 'Improve Linux build infrastructure, automate configuration and maintain delivery pipelines for application teams.'),
  demo('demo-5', 'Cloud Security Engineer', 'Pinegate Labs', 'India', 'Remote', ['Security', 'AWS', 'Terraform', 'CloudWatch', 'Python'], 'Develop cloud security guardrails and support engineering teams with infrastructure and telemetry automation.'),
  demo('demo-6', 'Infrastructure Engineer', 'Kaveri Digital', 'Bengaluru, India', 'Hybrid', ['Linux', 'Networking', 'Azure', 'Kubernetes', 'OpenTelemetry'], 'Maintain cloud infrastructure and service telemetry across engineering teams.')
];

export const splitList = (value = '') => value.split(/[,\n]+/).map(part => part.trim()).filter(Boolean);

function hasTerm(text, term) {
  const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp('(?:^|[^a-z0-9])' + escaped + '(?=$|[^a-z0-9])', 'i').test(text);
}

export function extractSkills(text) {
  return vocabulary.filter(skill => (skill === 'Go' ? /\b(?:Golang|Go language|Go programming)\b/i.test(text) : hasTerm(text, skill)));
}

export function inferMode(text) {
  if (/\bhybrid\b/i.test(text)) return 'Hybrid';
  if (/\bremote\b/i.test(text)) return 'Remote';
  if (/\bon[ -]?site\b|in[ -]office/i.test(text)) return 'Onsite';
  return 'Unspecified';
}

export function scoreJob(profile, job) {
  const explicit = splitList(profile.skills);
  const resume = profile.resume || '';
  const evidence = explicit.length || resume.trim();
  const skills = job.skills.length ? job.skills : extractSkills(job.description || '');
  const strengths = skills.filter(skill => explicit.some(item => item.toLowerCase() === skill.toLowerCase()) ||
    (skill === 'Go' ? /\b(?:Golang|Go language|Go programming)\b/i.test(resume) : hasTerm(resume, skill)));
  const gaps = skills.filter(skill => !strengths.includes(skill));
  const roleText = job.title.replace(/site reliability engineer/ig, 'SRE').toLowerCase();
  const roleMatch = splitList(profile.roles).some(role => {
    const phrase = role.replace(/site reliability engineer/ig, 'SRE').toLowerCase();
    const terms = phrase.replace(/[^a-z0-9\s]/g, '').split(/\s+/).filter(word => !/^(engineer|engineering|senior|junior|lead)$/.test(word));
    return roleText.includes(phrase) || (terms.length > 0 && terms.every(term => hasTerm(roleText, term)));
  });
  const preferred = splitList(profile.locations);
  const locationMatch = preferred.length === 0 || preferred.some(place => hasTerm(job.location, place));
  const modeMatch = profile.mode === 'Any' || profile.mode === job.mode;
  const employmentMatch = !profile.employment || profile.employment === 'Any' || !job.employment ||
    hasTerm(job.employment.replace(/-/g, ' '), profile.employment.replace(/-/g, ' '));
  const score = !evidence || !skills.length ? null :
    Math.round(75 * strengths.length / skills.length + 15 * Number(roleMatch) + 5 * Number(locationMatch) + 5 * Number(modeMatch));
  const keywordFit = evidence && skills.length ? Math.round(100 * strengths.length / skills.length) : null;
  const preferenceFit = Math.round((60 * Number(roleMatch)) + (25 * Number(locationMatch)) + (15 * Number(modeMatch)));
  const recommendation = score === null ? 'Needs more evidence' : score >= 75 ? 'Prioritize' : score >= 50 ? 'Review' : 'Lower priority';
  return { score, keywordFit, preferenceFit, strengths, gaps, roleMatch, locationMatch, modeMatch, employmentMatch, recommendation };
}

export function makeKit(profile, job) {
  const match = scoreJob(profile, job);
  const contact = job.contact || 'Hiring team';
  const name = profile.name || '[Your name]';
  const experience = match.strengths.length
    ? 'My relevant experience includes ' + match.strengths.join(', ') + '.'
    : '[Add a specific, relevant example from your experience.]';
  const resumeLines = (profile.resume || '').split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  const relevantLines = resumeLines.filter(line => match.strengths.some(skill => hasTerm(line, skill)));
  const highlights = relevantLines.length ? relevantLines.map(line => '• ' + line).join('\n') : '[Add résumé bullets supported by your experience.]';
  const formal = profile.outreachTone === 'Formal';
  const greeting = formal ? 'Dear ' : 'Hi ';
  const signOff = formal ? 'Kind regards,' : 'Thanks,';
  const portfolio = profile.portfolio ? '\nPortfolio: ' + profile.portfolio : '';
  return {
    highlights: 'Target role: ' + job.title + '\n\n' + highlights,
    cover: 'Hello ' + contact + ',\n\nI’m applying for the ' + job.title + ' role at ' + job.company + '. ' + experience + '\n\nI’d welcome the opportunity to discuss how my background could support your team.\n\nBest,\n' + name + portfolio,
    referral: greeting + (job.contact || '[Contact name]') + ',\n\nI’m interested in the ' + job.title + ' role at ' + job.company + '. ' + experience + '\n\nIf you’re comfortable referring me or pointing me to the right person, I’d appreciate it. I’m happy to share my résumé and the role details.\n\n' + signOff + '\n' + name + (job.url ? '\nJob posting: ' + job.url : '') + portfolio
  };
}

export function webUrl(value) {
  try {
    const url = new URL(value);
    if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) return url.href;
  } catch {}
  return '';
}

function identity(url) {
  const parsed = new URL(url);
  for (const key of [...parsed.searchParams.keys()]) {
    if (key.startsWith('utm_') || ['source', 'ref'].includes(key)) parsed.searchParams.delete(key);
  }
  parsed.searchParams.sort();
  return parsed.hostname.replace(/^www\./, '') + parsed.pathname.replace(/\/$/, '') + parsed.search;
}

export function findDuplicate(jobs, job) {
  const url = webUrl(job.url);
  return jobs.find(existing => {
    if (existing.id === job.id) return true;
    const other = webUrl(existing.url);
    if (url && other) return identity(url) === identity(other);
    return existing.source !== 'Demo' && job.source !== 'Demo' &&
      ['company', 'title', 'location'].every(key => existing[key].trim().toLowerCase() === job[key].trim().toLowerCase());
  });
}

export function recommendRoute(job, match, currentTime = Date.now()) {
  const age = (currentTime - Date.parse(job.postedAt)) / 3600000;
  const fresh = age >= 0 && age <= 24;
  const strong = (match?.score ?? 0) >= 75;
  const reachable = Boolean(job.contactEmail || job.contactUrl);
  if (job.appliedAt) return { route: reachable ? 'Follow up after applying' : 'Application recorded',
    reason: 'You already recorded a submission for this role.' };
  if (reachable && strong && fresh) return { route: 'Apply, then ask for a referral',
    reason: 'A strong match was posted within the last day and you have a contact.' };
  if (reachable) return { route: 'Referral first',
    reason: 'You have a named contact with a recorded way to reach them.' };
  return { route: 'Apply directly',
    reason: fresh ? 'The posting is recent and there is no reachable referral contact.' : 'No reachable contact is recorded for this role.' };
}

export function routeFor(job) {
  return job.contact ? 'Referral' : 'Direct';
}
