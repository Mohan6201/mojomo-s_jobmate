export function splitSkills(value) {
  const unique = new Map();
  for (const text of value.split(/[,;|•\n]/)) {
    const skill = text.trim();
    if (skill && !unique.has(skill.toLowerCase())) unique.set(skill.toLowerCase(), skill);
  }
  return [...unique.values()];
}
