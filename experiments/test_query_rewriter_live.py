
import asyncio

from backend.services.query_rewriter import rewrite_search_query


async def main():
    history = [
        {
            "role": "user",
            "content": "Who is Spider-Man?",
        },
        {
            "role": "assistant",
            "content": (
                "Spider-Man is Peter Parker, "
                "a Marvel superhero."
            ),
        },
    ]

    original_question = "Who created him?"

    print(f"\nOriginal question: {original_question}")

    rewritten_question = await rewrite_search_query(
        question=original_question,
        conversation_history=history,
    )

    print(f"Rewritten query:  {rewritten_question}\n")


if __name__ == "__main__":
    asyncio.run(main())
