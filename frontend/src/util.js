export const SEVERITIES = ["critical", "high", "medium", "low"];
export const SEV_LABEL = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
export const SEV_HI = { critical: "अति गंभीर", high: "गंभीर", medium: "मध्यम", low: "निम्न" };

export const STATUS_LABEL = {
  new: "New · awaiting review",
  verified: "Verified",
  resources_approved: "Resources approved",
  in_progress: "Response in progress",
  resolved: "Resolved",
  false_report: "False / unrelated",
};

export const LABELS = {
  trapped: "People trapped", rising_water: "Water rising", structural_collapse: "Structural collapse",
  electrocution: "Electrocution risk", drowning_risk: "Drowning / swept away", medical_emergency: "Medical emergency",
  missing_person: "Missing person", fire: "Fire", snake_bite: "Snake bite", contaminated_water: "Contaminated water",
  no_food_water: "No food / water", road_blocked: "Road blocked", livestock_loss: "Livestock at risk",
  elderly: "Elderly", children: "Children", infants: "Infants", pregnant: "Pregnant", disabled: "Disabled",
  sick: "Sick", injured: "Injured",
  rescue_boat: "Rescue boat", evacuation: "Evacuation", medical: "Medical aid", ambulance: "Ambulance", food: "Food",
  drinking_water: "Drinking water", shelter: "Shelter", search: "Search", power_cut: "Power isolation", information: "Information",
  rescue_team: "Rescue team", boat: "Boat", search_team: "Search & dive team", medical_team: "Medical team",
  medical_kit: "Medical kit", food_packet: "Food packets", water_litres: "Water (L)", shelter_place: "Camp places",
  power_crew: "Power crew",
};
export const label = (k) => LABELS[k] || (k || "").replace(/_/g, " ");

export const SOURCE_ICON = {
  sms: "SMS", whatsapp: "WA", social_media: "SOC", helpline_call: "CALL", voice_note: "VOICE", web_upload: "WEB",
};

const IST = { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false };
export const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-GB", IST) : "-");
export const fmtDateTime = (iso) =>
  iso ? new Date(iso).toLocaleString("en-GB", { ...IST, day: "2-digit", month: "short" }) + " IST" : "-";

export function ago(iso) {
  if (!iso) return "";
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m ago`;
}

export const pct = (x) => `${Math.round((x || 0) * 100)}%`;
