import { ConfirmAction } from "@/components/ui/confirm-action";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Package, useArchivePackageMutation } from "./packagesApi";
import { packageErrorText } from "./words";

/** Archive a package, or restore it: the editor's button (`trigger`) or a row's menu (`open`). */
export function PackageArchive({ item, trigger, open, onOpenChange }: { item: Package; trigger?: boolean; open?: boolean; onOpenChange?: (open: boolean) => void }) {
  const fill = useFilledBoardText();
  const [archive] = useArchivePackageMutation();
  const label = fill(item.archived ? "Restore the package" : "Archive the package");
  return (
    <ConfirmAction size="default" trigger={trigger ? label : undefined} open={open} onOpenChange={onOpenChange} danger={!item.archived && !trigger}
      title={fill(item.archived ? "Restore {name}?" : "Archive {name}?", { name: item.name })}
      description={<p>{fill(item.archived ? "It can be chosen for clients again. It asks for a new code." : "It is kept and can be restored, but no client can be given it. A package that clients are meant to have cannot be archived. It asks for a new code.")}</p>}
      confirmLabel={label} success={fill(item.archived ? "Package restored." : "Package archived.")} version={item.version} describe={packageErrorText}
      run={(version) => archive({ id: item.id, version, restore: item.archived })} />
  );
}
