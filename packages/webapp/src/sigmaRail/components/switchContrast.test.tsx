import { Switch } from '@sb/webapp-core/components/ui/switch';
import { render, screen } from '@testing-library/react';

import { THEMES, tokenContrast } from '../../tests/utils/tokenContrast';

/**
 * #1487: a switch that is off can be seen. Its track stands out (3:1) from every fill a switch sits on, and
 * its knob stands out from the track, so the side the knob is on is clear. The colours are read from the
 * shared switch's own classes.
 */
const colors = () => {
  render(<Switch aria-label="Example" />);
  const track = screen.getByRole('switch');
  return {
    track: track.className.match(/data-\[state=unchecked\]:bg-([\w-]+)/)![1],
    knob: track.firstElementChild!.className.match(/(?:^| )bg-([\w-]+)/)![1],
  };
};

describe.each(THEMES)('a switch that is off, in %s', (theme) => {
  it.each(['card', 'background', 'popover', 'muted'])('has a track that stands out at 3:1 or better on %s', (fill) => {
    expect(tokenContrast(theme, colors().track, fill)).toBeGreaterThanOrEqual(3);
  });

  it('has a knob that stands out at 3:1 or better on its track', () => {
    const { track, knob } = colors();
    expect(tokenContrast(theme, knob, track)).toBeGreaterThanOrEqual(3);
  });
});

it('measures the off track on a card at 4.74:1 in the light theme and 7.85:1 in the dark', () => {
  const { track } = colors();
  expect(tokenContrast(':root', track, 'card')).toBeCloseTo(4.74, 2);
  expect(tokenContrast('.dark', track, 'card')).toBeCloseTo(7.85, 2);
});
