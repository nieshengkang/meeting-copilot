export const actions = {
  confirm: '确认决定', revise: '修订', reconfirm: '重新确认', withdraw: '记录业务撤回',
  revoke: '撤销本人确认', forget: '删除整条记忆',
};
export const states = {
  current: '生效', stale: '待复核', withdrawn: '业务撤回', revoked: '本人已撤销',
  superseded: '被替代', archived: '仅剩历史',
};
