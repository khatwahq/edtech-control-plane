interface CustomLegendProps {
  stagesData: [string, number][];
  colors: string[];
  title: string;
  noun: string;
}

const CustomLegend = ({ stagesData, colors, title, noun }: CustomLegendProps) => (
  <div className="w-full xl:w-auto xl:shrink-0 lg:pl-4">
    <h3 className="text-sm font-medium mb-3 text-gray-700">{title}</h3>
    <div className="max-h-[250px] overflow-y-auto pr-2 scrollbar-thin scrollbar-thumb-gray-300 scrollbar-track-gray-100">
      <ul className="space-y-2">
        {stagesData.map(([stage, count], index) => (
          <li key={stage} className="flex items-center gap-3 p-2 hover:bg-gray-50 rounded">
            <div className="w-3 h-3 rounded-full flex-shrink-0" style={{ backgroundColor: colors[index] }} />
            <div className="flex-1 min-w-0 overflow-hidden">
              <span className="block text-sm font-medium text-gray-900 break-words" title={stage}>{stage}</span>{" "}
              <span className="block text-xs text-gray-500">{count} {count === 1 ? noun.replace(/s$/, "") : noun}</span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  </div>
);

export default CustomLegend;
