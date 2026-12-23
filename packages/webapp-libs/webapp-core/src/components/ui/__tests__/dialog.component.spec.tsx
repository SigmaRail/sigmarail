import { fireEvent, screen } from '@testing-library/react';

import { render } from '../../../tests/utils/rendering';
import { Dialog, DialogContent, DialogHeader } from '../dialog';

describe('UI/Dialog: Component', () => {
  const content = 'content';
  const header = 'header';

  it('should be open', async () => {
    render(
      <Dialog open={true}>
        <DialogContent>{content}</DialogContent>
      </Dialog>
    );

    expect(await screen.findByText(content)).toBeInTheDocument();
  });
  it('should have custom header', async () => {
    render(
      <Dialog open={true}>
        <DialogHeader>{header}</DialogHeader>
        <DialogContent>{content}</DialogContent>
      </Dialog>
    );

    expect(await screen.findByText(content)).toBeInTheDocument();
    expect(await screen.findByText(header)).toBeInTheDocument();
  });
  it('should be close', async () => {
    render(
      <Dialog defaultOpen={false} open={false}>
        <DialogContent>{content}</DialogContent>
      </Dialog>
    );

    expect(screen.queryByText(content)).toBeNull();
  });
  it('should be call onClose on IconContainer submit', async () => {
    const onOpenChange = jest.fn();

    render(
      <Dialog open={true} onOpenChange={onOpenChange}>
        <DialogContent>{content}</DialogContent>
      </Dialog>
    );

    fireEvent.click(await screen.findByTestId('dialog-icon-container'));
    expect(onOpenChange).toHaveBeenCalled();
  });

  // jsdom has no layout: these prove the classes that set the size and position, not the drawn pixels.
  it('gives the close button a 44 px press area around a 16 px icon centred 24 px from the corner', async () => {
    render(
      <Dialog open={true}>
        <DialogContent>{content}</DialogContent>
      </Dialog>
    );

    const close = await screen.findByRole('button', { name: 'Close' });
    // 2 px from the edges + half of 44 px = 24 px, where the icon's centre was at 16 px + half of 16 px.
    expect(close).toHaveClass('absolute', 'right-0.5', 'top-0.5', 'h-11', 'w-11');
    expect(close).toHaveClass('flex', 'items-center', 'justify-center');
    expect(close).not.toHaveClass('right-4');
    expect(close).not.toHaveClass('top-4');
    expect(close.querySelector('svg')).toHaveClass('h-4', 'w-4');
  });

  it("draws the close button's focus ring inside it, where the dialog's edge can't cut it off", async () => {
    render(
      <Dialog open={true}>
        <DialogContent>{content}</DialogContent>
      </Dialog>
    );

    const close = await screen.findByRole('button', { name: 'Close' });
    expect(close).toHaveClass('focus:ring-2', 'focus:ring-inset');
    expect(close).not.toHaveClass('focus:ring-offset-2');
  });

  it("keeps a header clear of the close button, and lets a header set its own right padding", () => {
    render(
      <Dialog open={true}>
        <DialogContent>
          <DialogHeader>{header}</DialogHeader>
          <DialogHeader className="px-4 pr-12">own padding</DialogHeader>
        </DialogContent>
      </Dialog>
    );

    expect(screen.getByText(header)).toHaveClass('pr-8');
    expect(screen.getByText('own padding')).toHaveClass('pr-12');
    expect(screen.getByText('own padding')).not.toHaveClass('pr-8');
  });
});
