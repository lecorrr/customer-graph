// Loads the Power BI model with Microsoft's own library, as Power BI's tools do: it knows the syntax,
// every property, and whether names lead anywhere. It does not calculate, so a wrong formula passes.
using Microsoft.AnalysisServices.Tabular;

var model = TmdlSerializer.DeserializeDatabaseFromFolder(args[0]).Model;
var problems = model.Validate().Errors.Select(error => error.Message).ToList();

foreach (var table in model.Tables)
{
    foreach (var partition in table.Partitions)
    {
        if (partition.Source is not EntityPartitionSource { ExpressionSource: not null })
            problems.Add($"{table.Name}: its rows do not come from the lakehouse");
    }
}

problems.ForEach(Console.Error.WriteLine);
Console.WriteLine($"{model.Tables.Count} tables, {model.Relationships.Count} relationships, "
    + $"{model.Tables.Sum(table => table.Measures.Count)} measures, {problems.Count} problems");
return problems.Count == 0 ? 0 : 1;
