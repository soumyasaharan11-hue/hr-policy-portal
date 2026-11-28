import csv
import os
from dotenv import load_dotenv
from pinecone import Pinecone, ServerlessSpec

load_dotenv()
INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "hr-policy-rag")


def upload_policies_to_pinecone():
    pc = Pinecone(api_key=os.getenv("PINECONE_API_KEY"))
    if INDEX_NAME not in [idx.name for idx in pc.list_indexes()]:
        pc.create_index(
            name=INDEX_NAME,
            dimension=1024,
            metric="cosine",
            spec=ServerlessSpec(cloud="aws", region="us-east-1"),
        )
    index = pc.Index(INDEX_NAME)

    docs = []
    with open("data/company_policies.csv", mode="r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            docs.append(row)

    embeddings = pc.inference.embed(
        model="multilingual-e5-large",
        inputs=[d["policy_text"] for d in docs],
        parameters={"input_type": "passage"},
    )

    vectors = [
        {
            "id": d["policy_id"],
            "values": emb["values"],
            "metadata": {"category": d["category"], "text": d["policy_text"]},
        }
        for d, emb in zip(docs, embeddings)
    ]
    index.upsert(vectors=vectors)
    print(f"✅ Successfully indexed {len(vectors)} policies from data/company_policies.csv into Pinecone.")


if __name__ == "__main__":
    upload_policies_to_pinecone()
