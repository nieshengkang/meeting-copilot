import { useRef, useState } from 'react';
import { FileAudio, FlaskConical, Loader2, Upload, X } from 'lucide-react';
import type { AudioChannel, ReplayMeetingOptions } from '../../types/contract';

export interface ReplayUploadModalProps {
  open: boolean;
  replaying: boolean;
  defaultTitle: string;
  error: string | null;
  onClose: () => void;
  onSubmit: (file: File, options: ReplayMeetingOptions) => Promise<void>;
}

export function ReplayUploadModal({
  open,
  replaying,
  defaultTitle,
  error,
  onClose,
  onSubmit,
}: ReplayUploadModalProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [meetingTitle, setMeetingTitle] = useState(defaultTitle);
  const [channel, setChannel] = useState<AudioChannel>('loopback');
  const [speed, setSpeed] = useState('1.0');

  if (!open) {
    return null;
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] ?? null;
    setSelectedFile(file);
    if (file && !meetingTitle.trim()) {
      setMeetingTitle(file.name.replace(/\.(wav|json)$/i, ''));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile) {
      return;
    }
    const parsedSpeed = Number(speed);
    const safeSpeed =
      Number.isFinite(parsedSpeed) && parsedSpeed >= 0.5 && parsedSpeed <= 20
        ? parsedSpeed
        : 1.0;

    try {
      await onSubmit(selectedFile, {
        meetingTitle: meetingTitle.trim() || selectedFile.name,
        channel,
        speed: safeSpeed,
      });
      setSelectedFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      onClose();
    } catch {
      // Error is rendered by store/modal error banner
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="replay-modal-title"
      data-testid="replay-upload-modal"
    >
      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="w-full max-w-md rounded-2xl border border-slate-200 bg-white shadow-xl"
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div className="flex items-center gap-2">
            <FlaskConical className="h-5 w-5 text-amber-600" />
            <div>
              <h2 id="replay-modal-title" className="text-base font-bold text-slate-900">
                模拟会议回放（导入 .wav / .json）
              </h2>
              <p className="text-xs text-slate-500">
                上传本地 PCM WAV 或 JSON 剧本，走真实重采样与 WS 事件流联调（不落盘留存音频）
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
            aria-label="关闭模拟回放弹窗"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 px-5 py-4">
          <div>
            <label
              htmlFor="replay-file-input"
              className="block text-xs font-semibold text-slate-700"
            >
              选择音频或剧本文件（.wav / .json，≤ 50MB）
            </label>
            <div className="mt-1.5 flex items-center gap-2">
              <input
                ref={fileInputRef}
                id="replay-file-input"
                data-testid="replay-file-input"
                type="file"
                accept=".wav,.json"
                onChange={handleFileChange}
                className="block w-full rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-indigo-50 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-indigo-700 hover:file:bg-indigo-100"
              />
            </div>
            {selectedFile ? (
              <div className="mt-1.5 flex items-center gap-1.5 text-xs text-slate-600">
                <FileAudio className="h-3.5 w-3.5 text-indigo-600" />
                <span className="truncate">{selectedFile.name}</span>
                <span className="text-slate-400">
                  ({(selectedFile.size / 1024).toFixed(1)} KB)
                </span>
              </div>
            ) : null}
          </div>

          <div>
            <label
              htmlFor="replay-meeting-title"
              className="block text-xs font-semibold text-slate-700"
            >
              模拟会议主题（可选）
            </label>
            <input
              id="replay-meeting-title"
              type="text"
              value={meetingTitle}
              onChange={(e) => setMeetingTitle(e.target.value)}
              placeholder="默认使用文件名"
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="replay-channel-select"
                className="block text-xs font-semibold text-slate-700"
              >
                默认通道
              </label>
              <select
                id="replay-channel-select"
                value={channel}
                onChange={(e) => setChannel(e.target.value as AudioChannel)}
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
              >
                <option value="loopback">他人（loopback）</option>
                <option value="mic">我（mic）</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="replay-speed-input"
                className="block text-xs font-semibold text-slate-700"
              >
                回放倍率（0.5 ~ 20.0）
              </label>
              <input
                id="replay-speed-input"
                type="number"
                min="0.5"
                max="20"
                step="0.5"
                value={speed}
                onChange={(e) => setSpeed(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          {error ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          ) : null}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3.5 rounded-b-2xl">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            取消
          </button>
          <button
            type="submit"
            data-testid="submit-replay-btn"
            disabled={!selectedFile || replaying}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-4 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-amber-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {replaying ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Upload className="h-3.5 w-3.5" />
            )}
            <span>{replaying ? '上传并启动中…' : '开始模拟回放'}</span>
          </button>
        </div>
      </form>
    </div>
  );
}
