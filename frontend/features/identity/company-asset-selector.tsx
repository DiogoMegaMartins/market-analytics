"use client";

import { useState } from "react";

type Company = { id: string; legal_name: string; display_name: string | null; status: string };
type Asset = { id: string; company_id: string; asset_type: string; name: string; status: string };
type Identifier = { asset_id: string | null; company_id: string | null; identifier_type: string; value: string };
type SearchResult = { company: Company; assets: Asset[]; identifiers: Identifier[] };
type Request = <T>(path: string, init?: RequestInit) => Promise<T>;

type Props = {
  request: Request;
  companyId: string;
  onCompanyChange: (id: string) => void;
  assetId?: string;
  onAssetChange?: (id: string) => void;
  showAssets?: boolean;
};

export default function CompanyAssetSelector({
  request, companyId, onCompanyChange, assetId = "", onAssetChange, showAssets = false,
}: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [selected, setSelected] = useState<SearchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function search() {
    if (!query.trim()) { setError("Introduz o nome da empresa, ticker ou identificador."); return; }
    setLoading(true); setError("");
    try {
      const data = await request<SearchResult[]>(`/assets/search?q=${encodeURIComponent(query.trim())}`);
      setResults(data);
      if (!data.length) setError("Não foram encontradas empresas acessíveis com esse termo.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível pesquisar empresas.");
    } finally { setLoading(false); }
  }

  function chooseCompany(id: string) {
    const item = results.find(result => result.company.id === id) || null;
    setSelected(item);
    onCompanyChange(id);
    onAssetChange?.("");
  }

  const identifiersFor = (item: SearchResult) => item.identifiers
    .filter(identifier => identifier.asset_id === null)
    .map(identifier => `${identifier.identifier_type}: ${identifier.value}`)
    .join(" · ");

  return <section className="company-asset-selector" aria-label="Seleção de empresa e ativo">
    <div className="company-search-row">
      <label className="field grow"><span>Pesquisar empresa</span>
        <input value={query} onChange={event => setQuery(event.target.value)}
          onKeyDown={event => { if (event.key === "Enter") { event.preventDefault(); void search(); } }}
          placeholder="Nome da empresa, ticker ou CIK" />
      </label>
      <button type="button" className="secondary" disabled={loading || !query.trim()} onClick={() => void search()}>
        {loading ? "A pesquisar…" : "Pesquisar"}
      </button>
    </div>
    {results.length > 0 && <label className="field company-result-select">
      <span>Resultados ({results.length})</span>
      <select value={companyId} onChange={event => chooseCompany(event.target.value)}>
        <option value="">Selecionar empresa</option>
        {results.map(item => <option key={item.company.id} value={item.company.id}>
          {item.company.display_name || item.company.legal_name} · {item.assets.length} ativo(s)
        </option>)}
      </select>
    </label>}
    {selected && selected.company.id === companyId && <div className="company-selected">
      <strong>{selected.company.display_name || selected.company.legal_name}</strong>
      <span>{selected.company.legal_name}</span>
      {identifiersFor(selected) && <small>{identifiersFor(selected)}</small>}
      <small>Estado: {selected.company.status}</small>
    </div>}
    {showAssets && selected && selected.company.id === companyId && <label className="field asset-result-select">
      <span>Ativo</span>
      <select value={assetId} onChange={event => onAssetChange?.(event.target.value)}>
        <option value="">Selecionar ativo</option>
        {selected.assets.map(asset => {
          const identifiers = selected.identifiers.filter(identifier => identifier.asset_id === asset.id)
            .map(identifier => identifier.value).join(", ");
          return <option key={asset.id} value={asset.id}>
            {asset.name} · {asset.asset_type}{identifiers ? ` · ${identifiers}` : ""}
          </option>;
        })}
      </select>
      {selected.assets.length === 0 && <small className="muted">Esta empresa ainda não tem ativos registados.</small>}
    </label>}
    {error && <p className="selector-message" role="status">{error}</p>}
  </section>;
}
