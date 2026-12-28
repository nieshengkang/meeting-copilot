import { useRef, useState } from 'react';
import { FileAudio, FlaskConical, Loader2, Upload, X } from 'lucide-react';
import type { AudioChannel, ReplayMeetingOptions } from '../../types/contract';
import {
  Button,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../ui';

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
      className="fixed inset-0 z-[60] flex items-center justify-center bg-[#14274b]/35 p-4 backdrop-blur-[4px] dark:bg-black/60"
      role="dialog"
      aria-modal="true"
      aria-labelledby="replay-modal-title"
      data-testid="replay-upload-modal"
    >
      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-[20px] border border-hairline bg-surface text-ink-primary shadow-modal"
      >
        <div className="flex items-center justify-between border-b border-hairline px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-status-warning/15 text-status-warning">
              <FlaskConical className="h-5 w-5" />
            </div>
            <div>
              <h2
                id="replay-modal-title"
                className="text-base font-semibold text-ink-primary"
              >
                模拟会议回放（导入 .wav / .json）
              </h2>
              <p className="text-xs text-ink-secondary">
                上传本地 PCM WAV 或 JSON 剧本进行会议演练（不落盘留存音频）
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
            aria-label="关闭模拟回放弹窗"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 px-5 py-4">
          <div>
            <label
              htmlFor="replay-file-input"
              className="block text-xs font-medium text-ink-primary"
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
                className="block w-full rounded-lg border border-border-soft bg-subtle/60 px-3 py-2 text-xs text-ink-primary file:mr-3 file:rounded-md file:border-0 file:bg-brand-soft file:px-2.5 file:py-1 file:text-xs font-medium file:text-brand hover:file:bg-brand/15 dark:file:text-brand-hover"
              />
            </div>
            {selectedFile ? (
              <div className="mt-1.5 flex items-center gap-1.5 text-xs text-ink-secondary">
                <FileAudio className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
                <span className="truncate">{selectedFile.name}</span>
                <span className="tabular-nums-strict text-ink-muted">
                  ({(selectedFile.size / 1024).toFixed(1)} KB)
                </span>
              </div>
            ) : null}
          </div>

          <div>
            <label
              htmlFor="replay-meeting-title"
              className="block text-xs font-medium text-ink-primary"
            >
              模拟会议主题（可选）
            </label>
            <Input
              id="replay-meeting-title"
              inputSize="sm"
              value={meetingTitle}
              onChange={(e) => setMeetingTitle(e.target.value)}
              placeholder="默认使用文件名"
              className="mt-1.5"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="replay-channel-select"
                className="block text-xs font-medium text-ink-primary"
              >
                默认通道
              </label>
              <div className="mt-1.5">
                <Select
                  value={channel}
                  onValueChange={(val) => setChannel(val as AudioChannel)}
                >
                  <SelectTrigger
                    id="replay-channel-select"
                    data-testid="replay-channel-select"
                    aria-label="默认通道"
                    className="h-[30px] text-xs"
                  >
                    <SelectValue placeholder="选择默认通道" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="loopback">他人发言（系统扬声器）</SelectItem>
                    <SelectItem value="mic">我的发言（麦克风）</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div>
              <label
                htmlFor="replay-speed-input"
                className="block text-xs font-medium text-ink-primary"
              >
                回放倍率（0.5 ~ 20.0）
              </label>
              <Input
                id="replay-speed-input"
                inputSize="sm"
                type="number"
                min="0.5"
                max="20"
                step="0.5"
                value={speed}
                onChange={(e) => setSpeed(e.target.value)}
                className="tabular-nums-strict mt-1.5"
              />
            </div>
          </div>

          {error ? (
            <div className="rounded-lg border border-status-danger/25 bg-status-danger/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-300">
              {error}
            </div>
          ) : null}
        </div>

        <div className="sticky bottom-0 flex items-center justify-end gap-2 rounded-b-2xl border-t border-hairline bg-surface px-5 py-3.5">
          <Button variant="secondary" size="sm" onClick={onClose}>
            取消
          </Button>
          <Button
            type="submit"
            variant="primary"
            size="sm"
            data-testid="submit-replay-btn"
            disabled={!selectedFile || replaying}
          >
            {replaying ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Upload className="h-3.5 w-3.5" />
            )}
            <span>{replaying ? '上传并启动中…' : '开始模拟回放'}</span>
          </Button>
        </div>
      </form>
    </div>
  );
}
