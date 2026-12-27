// A picture in the text of a DOCX: as it is, and as the export would leave it.
import { useTextPicture } from "../../api/review";
import type { ShownPicture } from "../../review/look";
import { t } from "../../strings";
import type { Drawing } from "./BlockRow";

interface Props {
  picture: ShownPicture;
  side: "b" | "a";
  drawing: Drawing;
}

export function TextPicture({ picture, side, drawing }: Props) {
  const { documentId, mode, changed, settled } = drawing;
  // What is hidden in it now; an image nothing is hidden in looks the same after.
  const state = side === "a" && picture.part !== null ? changed.get(picture.part) : undefined;
  const after = state === undefined ? null : { mode, state };
  const drawn = useTextPicture(documentId, picture.number, after, picture.shown && (after === null || settled));
  const size = { width: picture.width, aspectRatio: picture.ratio > 0 ? 1 / picture.ratio : undefined };
  if (!picture.shown || drawn.isError) {
    return <div className="picture none">{picture.shown ? t.review.pictureFailed : t.review.pictureNotShown}</div>;
  }
  return (
    <div className="picture" style={size}>
      {drawn.data !== undefined ? (
        <img src={drawn.data} alt={side === "a" ? t.review.pictureAfter : t.review.picture} draggable={false} />
      ) : (
        t.review.pictureLoading
      )}
    </div>
  );
}
