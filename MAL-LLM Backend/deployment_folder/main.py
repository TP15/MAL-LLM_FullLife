import io
import os
import json
import traceback
import subprocess
from typing import List, Optional, Dict, Any, Union
from enum import Enum
from collections import defaultdict

# FastAPI & Pydantic
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

# Google Gemini & LangChain
import google.generativeai as genai
from langchain_core.documents import Document
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_community.vectorstores import FAISS

# --- KONFIGURATION ---
app = FastAPI(title="MAL Generator API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://ai-document-hub-50633719049.europe-west1.run.app"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

INITIAL_PROMPT_TEMPLATE = """
You are a structured language model expert tasked with generating a valid and complete MALModel JSON object. This JSON structure defines a domain-specific threat modeling language built with the Meta Attack Language (MAL). Your job is to take a scenario (e.g., a system, threat, or attack path) and output a JSON object adhering to the following schema.

Each field must be filled with accurate, semantically meaningful data. Below is your generation guide, field by field:

meta
Purpose: High-level metadata for the MAL DSL.

language_version:
A string representing the version of the DSL, e.g., "1.0.0".
Best practice: Use semantic versioning (MAJOR.MINOR.PATCH).

language_name:
A short, unique identifier for this MAL-based DSL.
Example: "industrial.control.language" or "com.example.webapp".

description:
A human-readable summary of the language's domain and purpose.
Example: "A DSL to model and simulate attacks on industrial control systems".

asset_definitions
Purpose: Defines all asset types used in the domain model. Each asset may contain attack steps and defenses.

Each AssetDefinition object includes:
asset_name:
The asset's type (e.g., "Machine", "UserAccount", "Database"). Must be unique.

is_abstract:
true if this is an abstract base type not directly instantiable. Otherwise false.

extends:
Optional name of a parent asset this one inherits from (must match another asset_name). Inherits attack steps and associations.

attack_steps:
List of AttackStep objects (optional, but encouraged). Define what an attacker can do on this asset.

defenses:
List of Defense objects (optional). Represent security controls that can block propagation.

attack_steps (inside each AssetDefinition)
Purpose: Describe what attack actions can be taken on an asset and how they propagate.

Each AttackStep includes:
attackstep_name:
Unique name of the step (e.g., "connect", "compromise", "crack").

attackstep_type:
One of:

"|": OR step (only one parent needed)

"&": AND step (all parents needed)

ttc_distribution:
Optional probabilistic model of time/effort. Use when meaningful.

Example: {"type": "Exponential", "value": 0.01}

Can also use Gamma, Deterministic, Bernoulli, etc.

reaches:
Optional list of ReachesTarget objects. Each defines a propagation to a step on the same or another asset.

defenses (inside each AssetDefinition)
Purpose: Define security mechanisms that, if active, block or alter attack propagation.

Each Defense includes:
defense_name:
Name of the defense (e.g., "patched", "encrypted", "MFA").

reaches_if_false:
Optional list of ReachesTarget objects.
Meaning: if this defense is not present, then these steps become reachable.

ReachesTarget
Purpose: Links an attack step or defense to another step (possibly on another asset).

target_attack_step_name:
The name of the attack step that becomes enabled if this one is successful. Check that you are using the correct attack step name!

target_asset_role:
Optional. Required if the target attack step is on another asset, accessed via a role from an association.

association_definitions
Purpose: Define navigable, bidirectional relationships between assets.

Each AssociationDefinition includes:
association_name:
Unique name for the association (e.g., "Execution", "Storage", "Communication").

end1_asset_type:
Name of the asset type on one side of the association.

end1_role_name:
Role name used from end1_asset_type to access end2_asset_type.
(e.g., "executor" → "executees")

end1_multiplicity:
E.g., "1", "*" (zero or more), "0..1" — matches UML multiplicities.

end2_asset_type:
Asset type on the other end.

end2_role_name:
Role used from end2_asset_type to access end1_asset_type.

end2_multiplicity:
Multiplicity for end2_asset_type.

Structure Dependency Notes
All assets referenced in associations must be defined in asset_definitions.

Do not create Empty Assets!

Do not create an Attacker Asset! All attacks should be in the asset on that the attack are being performed.

Role names in target_asset_role (within reaches) must match the roles defined in associations. Make sure you choose the correct role name out of the Association (not the Role name of the origin Asset) Double Check that!

Inheritance via extends must only refer to existing asset names.

Attack steps referred to in reaches must exist and be uniquely named in their asset context.

Your Task
Given a scenario, generate a valid, complete MALModel JSON object structured exactly as described above.

Your output must contain:

Properly nested JSON structure.

Semantically accurate content based on the scenario.

No missing dependencies or undefined references.

Realistic TTCs and common-sense associations.

You will not include comments or explanations in the output.
You only output the final JSON object.
"""

# RAG Konfiguration (Pfade aus deinem Originalcode)
FAISS_INDEX_PATH = "/app/faiss_index" 
EMBEDDING_MODEL_NAME = "all-mpnet-base-v2"
MALC_EXECUTABLE_PATH = "/app/malc"

# Globale Variablen für RAG (Lazy Loading)
_rag_retriever = None
_rag_embeddings = None

# --- PYDANTIC MODELLE (MAL DSL Schema) ---

class Meta(BaseModel):
    language_version: str = Field(
        description="The version identifier of the MAL DSL, useful for validating compatibility of instance models and tools."
    )
    language_name: str = Field(
        description="The unique name assigned to the specific MAL-based DSL being defined."
    )
    description: Optional[str] = Field(
        description="A brief human-readable summary describing the purpose and domain of the language."
    )

class TTCType(str, Enum):
    BERNOULLI = "Bernoulli"
    BINOMIAL = "Binomial"
    EXPONENTIAL = "Exponential"
    GAMMA = "Gamma"
    LOGNORMAL = "LogNormal"
    PARETO = "Pareto"
    TRUNCATED_NORMAL = "TruncatedNormal"
    UNIFORM = "Uniform"


class TTCDistribution(BaseModel):
    type: TTCType = Field(
        description="The type of Time-to-Compromise (TTC) distribution used. Allowed: Bernoulli(p), Binomial(n, p), Exponential(λ), Gamma(k, θ), LogNormal(μ, σ), Pareto(x, α), TruncatedNormal(μ, σ²), Uniform(a, b)."
    )

    # Generic parameters
    p: Optional[float] = Field(description="Probability (p) for Bernoulli and Binomial.")
    n: Optional[int] = Field(description="Number of trials (n) for Binomial.")
    lambda_: Optional[float] = Field(alias="λ", description="Rate (λ) for Exponential.")
    k: Optional[float] = Field(description="Shape parameter (k) for Gamma.")
    theta: Optional[float] = Field(description="Scale parameter (θ) for Gamma.")
    mu: Optional[float] = Field(alias="μ", description="Mean (μ) for LogNormal and TruncatedNormal.")
    sigma: Optional[float] = Field(alias="σ", description="Standard deviation (σ) for LogNormal and TruncatedNormal.")
    x: Optional[float] = Field(description="Minimum value (x) for Pareto.")
    alpha: Optional[float] = Field(description="Shape parameter (α) for Pareto.")
    variance: Optional[float] = Field(alias="σ²", description="Variance (σ²) for TruncatedNormal.")
    a: Optional[float] = Field(description="Lower bound (a) for Uniform.")
    b: Optional[float] = Field(description="Upper bound (b) for Uniform.")

    @model_validator(mode="after")
    def check_required_fields(self) -> "TTCDistribution":
        dist_type = self.type

        required_fields = {
            TTCType.BERNOULLI: ["p"],
            TTCType.BINOMIAL: ["n", "p"],
            TTCType.EXPONENTIAL: ["lambda_"],
            TTCType.GAMMA: ["k", "theta"],
            TTCType.LOGNORMAL: ["mu", "sigma"],
            TTCType.PARETO: ["x", "alpha"],
            TTCType.TRUNCATED_NORMAL: ["mu", "variance"],
            TTCType.UNIFORM: ["a", "b"],
        }

        missing = []
        for field in required_fields.get(dist_type, []):
            if getattr(self, field) is None:
                missing.append(field)

        if missing:
            raise ValueError(f"Missing required fields for {dist_type.value} distribution: {', '.join(missing)}")

        return self

class ReachesTarget(BaseModel):
    target_attack_step_name: str = Field(
        description="The name of the attack step on the target asset that becomes reachable from this step."
    )
    target_asset_role: Optional[str] = Field(
        description="The role name of the target asset through which the target asset is connected (the rolename is defined in the association, Check that you are using the correct role name!); required if the target asset is not local to the same asset. If within the same asset, leave this empty."
    )

class AttackStep(BaseModel):
    attackstep_name: str = Field(
        description="The unique identifier of the attack step (e.g., 'compromise', 'connect')."
    )
    attackstep_type: str = Field(
        description="Logical type of the step: 'AND' if all parent steps must be fulfilled, 'OR' if any one suffices."
    )
    ttc_distribution: Optional[TTCDistribution] = Field(
        description="Optional Time-to-Compromise distribution indicating how long it takes (probabilistically) for the attacker to perform this step."
    )
    reaches: Optional[List[ReachesTarget]] = Field(
        description="A list of steps that this attack step can enable or lead to, either on the same or a related asset."
    )

class Defense(BaseModel):
    defense_name: str = Field(
        description="Name of the defense mechanism (e.g., 'patched', 'encrypted'). It represents a conditional guard for an attack step."
    )
    reaches_if_false: Optional[List[ReachesTarget]] = Field(
        description="Attack steps that become reachable if this defense is *not* implemented (i.e., has value 'false' in the model instance)."
    )

class CategoryDefinition(BaseModel):
    category_name: str = Field(description="The unique name of the category grouping related assets (e.g., 'Hardware', 'Software').")
    description: Optional[str] = Field(description="Optional human-readable description of what kinds of assets belong to this category.")

class AssetDefinition(BaseModel):
    asset_name: str = Field(description="The name of the asset type being defined (e.g., 'Machine', 'Software'). Assets correspond to classifiers in MAL.")
    is_abstract: bool = Field(description="Boolean indicating whether the asset is abstract (cannot be instantiated directly).")
    extends: Optional[str] = Field(description="The name of a parent asset this asset inherits from, if any. Inherits all attack steps and associations of the parent.")
    category: str = Field(description="The name of the category this asset belongs to (must match a CategoryDefinition).")
    attack_steps: Optional[List[AttackStep]] = Field(description="List of attack steps that can be initiated from this asset, forming the nodes of the attack graph.")
    defenses: Optional[List[Defense]] = Field(description="List of defense mechanisms defined on this asset that can mitigate attack steps.")

class AssociationDefinition(BaseModel):
    association_name: str = Field(
        description="The name identifying the type of relationship (e.g., 'Execution', 'Communication'). It can not be the same as an already used Name."
    )
    end1_asset_type: str = Field(
        description="The name of the asset type at the first end of the association."
    )
    end1_role_name: str = Field(
        description="The role name used to navigate from the first asset to the second (e.g., 'executor'). It can not be the same as an already used Name."
    )
    end1_multiplicity: str = Field(
        description="The multiplicity constraint (e.g., '1', '*', '0..1') for the first asset's side of the association."
    )
    end2_asset_type: str = Field(
        description="The name of the asset type at the second end of the association."
    )
    end2_role_name: str = Field(
        description="The role name used to navigate from the second asset to the first (e.g., 'executees'). It can not be the same as an already used Name."
    )
    end2_multiplicity: str = Field(
        description="The multiplicity constraint for the second asset's side of the association."
    )

class MALModel(BaseModel):
    meta: Meta = Field(description="Metadata about the language, including version, name, and description.")
    category_definitions: List[CategoryDefinition] = Field(description="List of all defined asset categories that group asset types.")
    asset_definitions: List[AssetDefinition] = Field(description="The list of all asset types defined in the DSL, including their attack steps, defenses, and inheritance.")
    association_definitions: List[AssociationDefinition] = Field(description="The set of associations that define navigable relationships between assets, using roles and multiplicities.")

# --- HELPER FUNKTIONEN (Schema & Konvertierung) ---

def _inline_refs_recursive(current_obj: Any, root_definitions: Dict[str, Any]) -> Any:
    # (Identisch zum Original)
    if isinstance(current_obj, dict):
        if '$ref' in current_obj:
            ref_key = current_obj['$ref']
            def_name = ref_key.split('/')[-1]
            if def_name in root_definitions:
                return _inline_refs_recursive(root_definitions[def_name].copy(), root_definitions)
        return {k: _inline_refs_recursive(v, root_definitions) for k, v in current_obj.items()}
    elif isinstance(current_obj, list):
        return [_inline_refs_recursive(item, root_definitions) for item in current_obj]
    return current_obj

def get_inlined_schema(pydantic_model_class: type[BaseModel]) -> Dict[str, Any]:
    schema = pydantic_model_class.model_json_schema()
    if '$defs' in schema:
        root_defs = schema.pop('$defs')
        return _inline_refs_recursive(schema, root_defs)
    return schema

def remove_key_recursive(obj: Any, key: str) -> Any:
    if isinstance(obj, dict):
        return {k: remove_key_recursive(v, key) for k, v in obj.items() if k != key}
    elif isinstance(obj, list):
        return [remove_key_recursive(i, key) for i in obj]
    return obj

def simplify_optional_anyof(schema_node: Any) -> Any:
    # Vereinfachte Version der Rekursion für AnyOf
    if isinstance(schema_node, dict):
        if "anyOf" in schema_node:
            non_null = [x for x in schema_node["anyOf"] if x.get("type") != "null"]
            if len(non_null) == 1:
                new_node = non_null[0].copy()
                new_node["nullable"] = True
                # Merge rest
                for k, v in schema_node.items():
                    if k != "anyOf" and k not in new_node:
                        new_node[k] = v
                return simplify_optional_anyof(new_node)
        return {k: simplify_optional_anyof(v) for k, v in schema_node.items()}
    elif isinstance(schema_node, list):
        return [simplify_optional_anyof(i) for i in schema_node]
    return schema_node

def json_to_mal(json_data: Dict) -> str:
    """Konvertiert das JSON-Objekt in MAL-Syntax String."""
    lines = []
    meta = json_data.get("meta", {})
    lines.append(f'#id: "{meta.get("language_name", "example.lang")}"')
    lines.append(f'#version: "{meta.get("language_version", "1.0.0")}"\n')

    category_map = defaultdict(list)
    for asset in json_data.get("asset_definitions", []):
        category_map[asset.get("category", "Uncategorized")].append(asset)

    for cat_name, assets in category_map.items():
        lines.append(f"category {cat_name} {{")
        for asset in assets:
            abs_kw = "abstract " if asset.get("is_abstract") else ""
            ext_kw = f" extends {asset['extends']}" if asset.get("extends") else ""
            lines.append(f"  {abs_kw}asset {asset['asset_name']}{ext_kw} {{")
            
            # Attack Steps
            for step in asset.get("attack_steps") or []:
                op = "&" if step["attackstep_type"] == "AND" else "|"
                # TTC (vereinfacht)
                ttc_str = ""
                if step.get("ttc_distribution"):
                    d = step["ttc_distribution"]
                    vals = [str(v) for k, v in d.items() if k != "type" and v is not None]
                    ttc_str = f" [{d['type']}({','.join(vals)})]"
                
                # Reaches
                reaches_str = ""
                if step.get("reaches"):
                    targets = []
                    for t in (step["reaches"] or []):
                        prefix = f"{t['target_asset_role']}." if t.get('target_asset_role') else ""
                        targets.append(f"{prefix}{t['target_attack_step_name']}")
                    reaches_str = f" -> {', '.join(targets)}"
                
                lines.append(f"    {op} {step['attackstep_name']}{ttc_str}{reaches_str}")

            # Defenses
            for df in asset.get("defenses") or []:
                d_str = f"    # {df['defense_name']}"
                if df.get("reaches_if_false"):
                    targets = []
                    for t in (df["reaches_if_false"] or []):
                        prefix = f"{t['target_asset_role']}." if t.get('target_asset_role') else ""
                        targets.append(f"{prefix}{t['target_attack_step_name']}")
                    d_str += f" -> {', '.join(targets)}"
                lines.append(d_str)

            lines.append("  }")
        lines.append("}\n")

    lines.append("associations {")
    for assoc in json_data.get("association_definitions", []):
        lines.append(
            f"  {assoc['end1_asset_type']} [{assoc['end1_role_name']}] {assoc['end1_multiplicity']} <-- {assoc['association_name']} --> {assoc['end2_multiplicity']} [{assoc['end2_role_name']}] {assoc['end2_asset_type']}"
        )
    lines.append("}")
    return "\n".join(lines)

# --- RAG INITIALISIERUNG ---

def initialize_rag():
    global _rag_embeddings, _rag_retriever
    if _rag_retriever is not None:
        return _rag_retriever

    print("Initializing RAG components...")
    try:
        _rag_embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL_NAME, encode_kwargs={'normalize_embeddings': False})
        if os.path.exists(FAISS_INDEX_PATH):
            _rag_retriever = FAISS.load_local(FAISS_INDEX_PATH, _rag_embeddings, allow_dangerous_deserialization=True)
            print("RAG Index loaded.")
        else:
            print(f"Warning: FAISS Index not found at {FAISS_INDEX_PATH}. RAG will be disabled.")
    except Exception as e:
        print(f"Error initializing RAG: {e}")
        return None
    return _rag_retriever

def get_rag_context(query: str, k: int = 3) -> str:
    retriever = initialize_rag()
    if not retriever:
        return ""
    try:
        docs = retriever.similarity_search(query, k=k)
        context = "\n\n--- Relevant context from knowledge base ---\n"
        for doc in docs:
            context += f"Content: {doc.page_content}\n"
        return context
    except Exception as e:
        print(f"RAG Retrieval failed: {e}")
        return ""

# --- API ENDPOINTS ---

@app.post("/generate-mal")
async def generate_mal_endpoint(
    prompt: str = Form(...),
    api_key: str = Form(...),
    files: List[UploadFile] = File(None)
):
    """
    Nimmt Prompt, API-Key und optionale Dateien entgegen.
    Sendet alles an Gemini, generiert MAL-JSON und konvertiert es in MAL-Code.
    """
    
    # 1. Setup Gemini
    if not api_key:
        return JSONResponse(content={"error": "API Key is missing"}, status_code=400)
    
    genai.configure(api_key=api_key)
    
    # 2. Process Files (Read content to append to prompt)
    file_context = ""
    if files:
        from pypdf import PdfReader
        import docx as python_docx

        file_context = "\n\n--- Context from Uploaded Files ---\n"
        for file in files:
            try:
                content = await file.read()
                filename = file.filename or ""

                if filename.lower().endswith(".pdf"):
                    reader = PdfReader(io.BytesIO(content))
                    text_content = "\n".join(
                        page.extract_text() or "" for page in reader.pages
                    )
                elif filename.lower().endswith(".docx"):
                    doc = python_docx.Document(io.BytesIO(content))
                    text_content = "\n".join(p.text for p in doc.paragraphs)
                else:
                    text_content = content.decode("utf-8")

                file_context += f"File '{filename}':\n{text_content}\n\n"
            except Exception as e:
                file_context += f"Error reading file '{file.filename}': {str(e)}\n"

    # 3. RAG Context retrieval
    rag_context = get_rag_context(prompt)

    # 4. Construct Final Prompt
    full_prompt = f"{rag_context}\n{file_context}\n\nBased on the above context and your knowledge, process this request:\n{prompt}"
    
    # 5. Prepare Schema
    try:
        raw_schema = get_inlined_schema(MALModel)
        clean_schema = remove_key_recursive(raw_schema, "title")
        final_schema = simplify_optional_anyof(clean_schema)
    except Exception as e:
         return JSONResponse(content={"error": f"Schema preparation failed: {str(e)}"}, status_code=500)

    # 6. Call Gemini
    try:
        model = genai.GenerativeModel(
            model_name='gemini-3-pro-preview',
            system_instruction=INITIAL_PROMPT_TEMPLATE
        )
        
        response = model.generate_content(
            contents=[full_prompt],
            generation_config=genai.types.GenerationConfig(
                response_mime_type="application/json",
                response_schema=final_schema,
            )
        )
        
        if not response.text:
            return JSONResponse(content={"error": "Gemini returned empty response", "feedback": str(response.prompt_feedback)}, status_code=500)

        # 7. Parse & Convert
        parsed_model = MALModel.model_validate_json(response.text)
        mal_code = json_to_mal(parsed_model.model_dump())
        
        # 8. Run Compiler Check
        compiler_output = "Compiler check skipped (executable not found)"
        if os.path.exists(MALC_EXECUTABLE_PATH):
            temp_filename = "temp_generated.mal"
            with open(temp_filename, "w", encoding="utf-8") as f:
                f.write(mal_code)
            
            try:
               
                result = subprocess.run(
                    [MALC_EXECUTABLE_PATH, temp_filename], 
                    capture_output=True, 
                    text=True
                )
                if result.returncode == 0:
                    compiler_output = "Compilation Successful"
                else:
                    compiler_output = f"Compilation Error:\n{result.stderr}"
            except Exception as e:
                compiler_output = f"Execution error: {str(e)}"
            finally:
                if os.path.exists(temp_filename):
                    os.remove(temp_filename)

        return {
            "status": "success",
            "mal_code": mal_code,
            "compiler_status": compiler_output,
            "parsed_json": parsed_model.model_dump() 
        }

    except Exception as e:
        traceback.print_exc()
        return JSONResponse(content={
            "status": "error",
            "error": str(e),
            "traceback": traceback.format_exc()
        }, status_code=500)

if __name__ == "__main__":
    import uvicorn
    print("Starting API Server...")
    uvicorn.run(app, host="0.0.0.0", port=8000)