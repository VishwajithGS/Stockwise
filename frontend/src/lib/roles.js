export const ROLES = {
  OWNER: 'OWNER',
  INVENTORY_MANAGER: 'INVENTORY_MANAGER',
  SALES_STAFF: 'SALES_STAFF',
}

export const ALL_ROLES = Object.values(ROLES)
export const MANAGERS = [ROLES.OWNER, ROLES.INVENTORY_MANAGER]
export const OWNER_ONLY = [ROLES.OWNER]

export const ROLE_LABELS = {
  OWNER: 'Owner',
  INVENTORY_MANAGER: 'Inventory manager',
  SALES_STAFF: 'Sales staff',
}

export function hasRole(user, roles) {
  return !!user && (!roles || roles.includes(user.role))
}
