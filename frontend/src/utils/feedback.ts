export function bookmarkNotice(marked: boolean) {
  return marked ? '已标记为没听懂' : '已取消标疑';
}

export function summaryNotice(title: string) {
  const name = title.trim();
  if (!name || name === '未命名会议') return '会议纪要已生成';
  const chars = Array.from(name);
  const shortName = chars.length > 28 ? chars.slice(0, 27).join('') + '…' : name;
  return `「${shortName}」纪要已生成`;
}
