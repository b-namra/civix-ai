/* eslint-disable @next/next/no-img-element -- signed photo links change, so next/image cannot optimise them */
import type { PhotoAi, PhotoDetection } from "@/lib/api/staff-photos";

type Lang = "en" | "ne";

const WORDS = {
  title: { en: "Photo AI (automatic, advice only)", ne: "फोटो AI (स्वचालित, सल्लाह मात्र)" },
  pending: { en: "Photo AI is still checking this photo.", ne: "फोटो AI ले यो फोटो अझै जाँच्दै छ।" },
  off: { en: "Photo AI is off, so this photo was not checked.", ne: "फोटो AI बन्द छ, त्यसैले यो फोटो जाँचिएन।" },
  failed: { en: "Photo AI could not check this photo. The report is kept as sent.", ne: "फोटो AI ले यो फोटो जाँच्न सकेन। रिपोर्ट पठाए जस्तै राखिएको छ।" },
  none: { en: "No road damage found.", ne: "सडकमा क्षति भेटिएन।" },
  sure: { en: "sure", ne: "निश्चित" },
  crackNote: { en: "A crack counts as road damage but does not change the road's status.", ne: "चर्काइलाई सडक क्षति मानिन्छ, तर यसले सडकको अवस्था बदल्दैन।" },
  roadNote: { en: "Photo AI never closes or blocks a road by itself. Staff decide.", ne: "फोटो AI आफैँले कहिल्यै सडक बन्द गर्दैन। निर्णय कर्मचारीले गर्छन्।" },
  roadHint: { en: "Counted as one piece of road evidence:", ne: "सडक प्रमाणको एउटा अंशको रूपमा गनिएको:" },
  manyPhotos: { en: "Boxes are shown when a report has one photo.", ne: "रिपोर्टमा एउटा मात्र फोटो हुँदा बक्स देखाइन्छ।" },
  model: { en: "Model", ne: "मोडेल" },
} as const;

const CLASS_WORDS: Record<string, { en: string; ne: string }> = {
  pothole: { en: "Pothole", ne: "खाल्डो" },
  crack: { en: "Crack", ne: "चर्केको सडक" },
};

const CONDITION_WORDS: Record<string, { en: string; ne: string }> = {
  PASSABLE: { en: "passable", ne: "चल्न मिल्ने" },
  SHALLOW: { en: "shallow water", ne: "कम पानी" },
  DIFFICULT: { en: "difficult to pass", ne: "पार गर्न कठिन" },
  DANGEROUS: { en: "dangerous", ne: "खतरनाक" },
  IMPASSABLE: { en: "impassable", ne: "पार गर्न नसकिने" },
};

/** "Pothole", "Crack", or the class name made readable. */
export function damageLabel(label: string, lang: Lang): string {
  const known = CLASS_WORDS[label.toLowerCase()];
  if (known) return known[lang];
  const plain = label.replaceAll("_", " ").toLowerCase();
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}

/** 0.5953 -> "60%". */
export const percent = (confidence: number) => `${Math.round(confidence * 100)}%`;

/** A box (x1, y1, x2, y2 as 0-1 fractions) as CSS percentages, clamped to the photo. */
export function boxStyle(box: readonly number[]): { left: string; top: string; width: string; height: string } | null {
  if (box.length !== 4 || box.some((v) => !Number.isFinite(v))) return null;
  const clamp = (v: number) => Math.min(1, Math.max(0, v));
  const [x1, y1, x2, y2] = box.map(clamp);
  if (x2 <= x1 || y2 <= y1) return null;
  const pc = (v: number) => `${(v * 100).toFixed(2)}%`;
  return { left: pc(x1), top: pc(y1), width: pc(x2 - x1), height: pc(y2 - y1) };
}

/** The photo, shown upright, with the detector's boxes drawn over it. */
export function PhotoWithBoxes({ url, alt, detections, lang }: { url: string; alt: string; detections: PhotoDetection[]; lang: Lang }) {
  return (
    <div className="photo-ai-frame" data-testid="photo-ai-frame">
      <img src={url} alt={alt} />
      {detections.map((d, index) => {
        const style = boxStyle(d.box ?? []);
        if (!style) return null;
        const crack = d.class.toLowerCase() === "crack";
        return (
          <span key={index} className={`photo-ai-box${crack ? " is-crack" : ""}${(d.box?.[1] ?? 0) < 0.08 ? " tag-inside" : ""}`} style={style} data-testid="photo-ai-box" data-class={d.class} data-box={(d.box ?? []).join(",")}>
            <span className="photo-ai-tag">{damageLabel(d.class, lang)} {percent(d.confidence)}</span>
          </span>
        );
      })}
    </div>
  );
}

/** What photo AI said about one report's photos, labelled as automatic advice. */
export function PhotoAiSummary({ ai, lang, boxesShown }: { ai: PhotoAi; lang: Lang; boxesShown: boolean }) {
  const say = (key: keyof typeof WORDS) => WORDS[key][lang];
  const found = ai.status === "assessed" ? ai.detections ?? [] : [];
  const hasCrack = found.some((d) => d.class.toLowerCase() === "crack");
  const condition = ai.road_condition ? CONDITION_WORDS[ai.road_condition]?.[lang] ?? ai.road_condition.toLowerCase() : null;
  return (
    <div className="photo-ai-summary" data-testid="photo-ai-summary" data-status={ai.status}>
      <strong>{say("title")}</strong>
      {ai.status === "pending" && <p>{say("pending")}</p>}
      {ai.status === "not_assessed" && <p>{say("off")}</p>}
      {ai.status === "failed" && <p>{say("failed")}</p>}
      {ai.status === "assessed" && found.length === 0 && <p>{say("none")}</p>}
      {found.length > 0 && (
        <ul>
          {found.slice(0, 5).map((d, index) => (
            <li key={index} data-testid="photo-ai-finding">
              <b>{damageLabel(d.class, lang)}</b> · {percent(d.confidence)} {say("sure")}
            </li>
          ))}
        </ul>
      )}
      {found.length > 0 && !boxesShown && ai.photos > 1 && <p>{say("manyPhotos")}</p>}
      {hasCrack && <p>{say("crackNote")}</p>}
      {condition && <p>{say("roadHint")} {condition}</p>}
      <p>{say("roadNote")}</p>
      {ai.model_version && <small>{say("model")}: {ai.model_version}</small>}
    </div>
  );
}
