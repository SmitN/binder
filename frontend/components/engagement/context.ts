import type { EngagementDetail } from "@/lib/types";

export interface WorkspaceProps {
  engagement: EngagementDetail;
  /** Completed engagements are read-only: mutating calls 409, so edit actions are hidden. */
  readOnly: boolean;
  isAdmin: boolean;
  /** Re-fetch the engagement header (counts/status). */
  refreshEngagement: () => void;
}
