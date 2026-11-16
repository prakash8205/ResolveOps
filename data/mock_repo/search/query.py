def build_query(user_text: str) -> str:
    return f"name:({user_text})"      # user text passed unescaped to the query parser

def wildcard_sql(term: str) -> str:
    return "SELECT id FROM products WHERE name ILIKE %s"   # '%term%' -> sequential scan
