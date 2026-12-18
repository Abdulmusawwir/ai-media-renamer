/** Category distribution pie for the Staging page (presentational). */
import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip } from "recharts";

import { PIE_COLORS, type CategorySlice } from "./helpers";

export function CategoryChart({ data }: { data: CategorySlice[] }) {
  return (
    <div className="ui-surface ui-chart-card">
      <div className="mb-2 text-sm font-medium text-text-dim">
        Category distribution
      </div>
      {data.length === 0 ? (
        <div className="py-10 text-center text-xs text-text-dim">
          <div className="ui-empty">No data</div>
        </div>
      ) : (
        <>
          <div
            className="h-48"
            role="img"
            aria-label={`Category distribution: ${data
              .map((c) => `${c.name} ${c.value}`)
              .join(", ")}`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={data}
                  dataKey="value"
                  nameKey="name"
                  outerRadius={70}
                  label={(e: { name?: string; percent?: number }) =>
                    `${e.name} ${Math.round((e.percent ?? 0) * 100)}%`
                  }
                >
                  {data.map((_, i) => (
                    <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip
                  contentStyle={{
                    background: "#171a21",
                    border: "1px solid #2a2f3a",
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <ul className="sr-only">
            {data.map((c) => (
              <li key={c.name}>
                {c.name}: {c.value}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
