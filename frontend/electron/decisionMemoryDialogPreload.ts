import { ipcRenderer } from 'electron';

export type Panel = {
  title: string;
  lines: { text: string; range?: [number, number] }[];
  choices: string[];
};
const channel = 'j4:panel';
ipcRenderer.once(channel, (_, panel: Panel) => {
  const cancel = document.getElementById('cancel') as HTMLButtonElement;
  const body = document.getElementById('body')!;
  document.getElementById('title')!.textContent = panel.title;
  const answer = (n: number) => ipcRenderer.send(channel, n);
  cancel.onclick = () => answer(-1);
  for (const { text, range } of panel.lines) {
    const p = document.createElement('p');
    if (range) {
      const points = [...text];
      const mark = document.createElement('mark');
      mark.textContent = points.slice(...range).join('');
      p.append(points.slice(0, range[0]).join(''), mark, points.slice(range[1]).join(''));
    } else p.textContent = text;
    body.appendChild(p);
  }
  const buttons = [cancel];
  panel.choices.forEach((choice, i) => {
    const button = document.createElement('button');
    button.textContent = choice;
    button.onclick = () => answer(i);
    body.appendChild(button);
    buttons.push(button);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') answer(-1);
    if (e.key === 'Tab') {
      e.preventDefault();
      const i = buttons.indexOf(document.activeElement as HTMLButtonElement);
      buttons[(i + (e.shiftKey ? -1 : 1) + buttons.length) % buttons.length].focus();
    }
  });
  cancel.focus();
});
