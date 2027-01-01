import { useState } from "react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@sb/webapp-core/components/ui/tabs";
import { MARKET_SECTIONS, type MarketSection } from "../../routes";
import { DateNavigator } from "./DateNavigator";
import { BreadthTab } from "./market/BreadthTab";
import { LeadersTab } from "./market/LeadersTab";
import { OverviewTab } from "./market/OverviewTab";
import { ROTATION_START, RotationTab, type RotationView } from "./market/RotationTab";

const SECTION_LABEL: Record<MarketSection, string> = { overview: "Overview", breadth: "Breadth", rotation: "Rotation", leaders: "Leaders" };

interface MarketViewProps {
  /** The session the page reads, shared with the other pages. */
  asOf: string;
  /** The stored sessions, newest first. */
  availableDates: string[];
  onSelectDate: (date: string) => void;
  /** The tab shown, from the address. */
  section: MarketSection;
  onSelectSection: (section: MarketSection) => void;
  /** Opens a stock's own page on the chosen session, inside the app. */
  onOpenStock: (ticker: string) => void;
}

/** The Market page (issue 1654): four tabs, read in order, about one session. */
export function MarketView({ asOf, availableDates, onSelectDate, section, onSelectSection, onOpenStock }: MarketViewProps) {
  // Kept here so a link from another tab, or leaving and returning, finds Rotation as it was set.
  const [rotation, setRotation] = useState<RotationView>(ROTATION_START);
  const [session, setSession] = useState(asOf);
  if (session !== asOf) {
    setSession(asOf);
    setRotation({ ...rotation, back: 0 });
  }
  const openRotation = (view: Partial<RotationView>) => {
    setRotation({ ...ROTATION_START, trail: rotation.trail, ...view });
    onSelectSection("rotation");
  };
  return (
    <Tabs value={section} onValueChange={(value) => onSelectSection(value as MarketSection)} className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <div className="flex flex-wrap items-center justify-between gap-2 px-2 pt-2 sm:px-3">
        <TabsList>
          {MARKET_SECTIONS.map((id) => (
            <TabsTrigger key={id} value={id}>
              {SECTION_LABEL[id]}
            </TabsTrigger>
          ))}
        </TabsList>
        <DateNavigator currentDate={asOf} availableDates={availableDates} onChangeDate={onSelectDate} compact />
      </div>
      {/* The tabs lay themselves out by this width: Learn takes its share of the window. */}
      <TabsContent value={section} className="mt-0 min-h-0 flex-1 [container-name:market] [container-type:inline-size] space-y-2 overflow-y-auto p-2 sm:p-3">
        {section === "overview" ? <OverviewTab asOf={asOf} onSection={onSelectSection} onRotation={openRotation} /> : null}
        {section === "breadth" ? <BreadthTab asOf={asOf} /> : null}
        {section === "rotation" ? <RotationTab asOf={asOf} view={rotation} onView={setRotation} /> : null}
        {section === "leaders" ? <LeadersTab asOf={asOf} onRotation={openRotation} onOpenStock={onOpenStock} /> : null}
      </TabsContent>
    </Tabs>
  );
}
