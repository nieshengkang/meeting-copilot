import { useCallback } from 'react';
import { useMeetingStore, type MeetingStoreState, type StopConfirmation } from '../stores/meetingStore';

function currentConfirmation(state: MeetingStoreState, surface: StopConfirmation['surface']) {
  const target = state.stopConfirmation;
  return target?.surface === surface && !state.awaitingSessionStatus && state.meetingState !== 'idle' &&
    target.meetingId === (state.activeMeetingId ?? state.meetingId) &&
    target.meetingEpoch === state.meetingEpoch ? target : null;
}

/** The tray and main toolbar share one request. A stale click must not stop a newer meeting. */
export function useStopMeetingConfirmation(surface: StopConfirmation['surface']) {
  const canRequestStop = useMeetingStore((state) =>
    !state.awaitingSessionStatus && state.meetingState !== 'idle' && Boolean(state.activeMeetingId ?? state.meetingId));
  const target = useMeetingStore((state) => currentConfirmation(state, surface));
  const setStopConfirmOpen = useCallback((open: boolean) => {
    if (open) {
      useMeetingStore.getState().requestStopMeetingConfirmation(surface);
    } else if (target && useMeetingStore.getState().stopConfirmation === target) {
      useMeetingStore.setState({ stopConfirmation: null });
    }
  }, [surface, target]);

  function confirmStopMeeting(...args: Parameters<MeetingStoreState['confirmStopMeeting']>) {
    const latest = useMeetingStore.getState();
    if (!target || currentConfirmation(latest, surface) !== target) return false;
    try {
      return latest.confirmStopMeeting(...args);
    } finally {
      setStopConfirmOpen(false);
    }
  }
  return { canRequestStop, stopConfirmOpen: target !== null, setStopConfirmOpen, confirmStopMeeting };
}
