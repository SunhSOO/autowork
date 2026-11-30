// Keep both sources so the employee can review the combined draft before saving.
export function mergeSections(local, remote) {
  return remote.map((section, index) => {
    const own = local[index];
    const items = [];
    for (const item of [...section.items, ...own.items]) {
      const match = items.find(existing => existing.title === item.title);
      if (match) {
        match.details = [...new Set([...match.details, ...item.details])];
        const people=[...new Map([...(match.collaborators||[]),...(item.collaborators||[])].map(p=>[p.id,p])).values()];
        if(people.length)match.collaborators=people;
        const dates=[...new Set([...(match.dates||[]),...(item.dates||[])])].sort();
        if(dates.length)match.dates=dates;
      }
      else items.push({...item, details: [...item.details],...(item.dates?{dates:[...item.dates]}:{}),...(item.collaborators?{collaborators:item.collaborators.map(p=>({...p}))}:{})});
    }
    return {key: section.key, none: items.length === 0, items};
  });
}
