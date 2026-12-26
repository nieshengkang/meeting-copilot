import { analyze } from './report';
import type { ReviewSnapshot } from './sources';

self.onmessage = ({ data }: MessageEvent<ReviewSnapshot>) => {
  try {
    self.postMessage(analyze(data));
  } catch {
    // The originating text or an exception containing it must not cross the log boundary.
    self.postMessage(null);
  }
};
