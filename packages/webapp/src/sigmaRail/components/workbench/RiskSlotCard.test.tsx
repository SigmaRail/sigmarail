import { render, screen } from "@testing-library/react";
import { RiskSlotCard } from "./RiskSlotCard";

describe("RiskSlotCard", () => {
  it("does not render legacy risk settings as individual controls", () => {
    render(
      <RiskSlotCard
        riskConfigured
        riskMode={null}
        onChangeRiskMode={() => undefined}
        tranches={[{ trigger_r: 2.5, sell_pct: 0.2 }]}
        onChangeTranches={() => undefined}
        trailingStopPct={15}
        onChangeTrailingStopPct={() => undefined}
        maxHoldDays={63}
        onChangeMaxHoldDays={() => undefined}
        atrStopMultiplier={2}
        onChangeAtrStopMultiplier={() => undefined}
        maxStopLossPct={5}
        onChangeMaxStopLossPct={() => undefined}
        useAtrStops
        onChangeUseAtrStops={() => undefined}
        breakevenTimeStopDays={10}
        onChangeBreakevenTimeStopDays={() => undefined}
        breakevenRTrigger={1.5}
        onChangeBreakevenRTrigger={() => undefined}
        stopCooldownDays={10}
        onChangeStopCooldownDays={() => undefined}
      />,
    );

    expect(screen.getByRole("status")).toHaveTextContent(/legacy Risk settings/i);
    expect(screen.queryByLabelText(/T1|Trigger|Sell|Chandelier|Max hold|Risk ATR|Max stop|Time-stop|Breakeven|Cooldown/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
  });
});
