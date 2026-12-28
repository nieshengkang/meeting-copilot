import { CircleAlert, Info, TriangleAlert } from 'lucide-react';
import { Toaster } from 'sonner';
import './LingToaster.css';

const info = <Info size={17} aria-hidden="true" />;

export function LingToaster() {
  return (
    <Toaster
      className="ling-feedback"
      containerAriaLabel="消息提示"
      position="bottom-center"
      offset={46}
      mobileOffset={46}
      expand
      gap={8}
      duration={2550}
      icons={{
        info, success: info,
        warning: <TriangleAlert size={17} aria-label="注意" />,
        error: <CircleAlert size={17} aria-label="错误" />,
      }}
      toastOptions={{ unstyled: true, closeButtonAriaLabel: '关闭提示' }}
    />
  );
}
