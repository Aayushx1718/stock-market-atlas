"""Validate a private, licensed archive of dated headline metadata. No article bodies."""
import argparse
import json
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas.db import Listing, engine
from atlas.identifiers import as_of
from atlas.market_calendar import IST
from atlas.notifications import Article, Headline, append_headlines, locked


def import_archive(path, apply=False):
    if path.stat().st_size > 8_000_000:
        raise ValueError("Split archive into files of at most 8 MB")
    records = json.loads(path.read_text("utf-8-sig"))
    now = datetime.now(IST)
    with Session(engine("real")) as db:
        listings = {(l.exchange,l.key):l for l in db.scalars(select(Listing))}
        batch = []
        for row in records:
            if set(row) != {"source","title","url","published","listings"}:
                raise ValueError("Expected headline metadata and explicit listing identities only")
            article = Article.model_validate(row)
            if (article.url.scheme != "https" or article.url.username or article.url.password or
                    article.published > now or not article.title.strip() or not article.source.strip()):
                raise ValueError("Check source link, title and timestamp")
            day = article.published.astimezone(IST).date()
            for ref in row["listings"]:
                item = listings.get((ref["exchange"],ref["key"]))
                if not item or not ref["isin"] or as_of(item.exchange,item.key,item.isin,day) != ref["isin"]:
                    raise ValueError("Unverified article identity")
                article.verified_listing_ids.append(item.id)
            batch.append(article)
        count = select(func.count()).select_from(Headline)
        if apply:
            db.rollback()
            locked(db)
        before = db.scalar(count)
        append_headlines(db,batch,now)
        added = db.scalar(count)-before
        if apply:
            db.commit()
        else:
            db.rollback()
        return added


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--apply-authorized", action="store_true")
    args = parser.parse_args()
    print("Imported" if args.apply_authorized else "Would add", import_archive(args.file,args.apply_authorized))
