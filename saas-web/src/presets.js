export const BENCHMARK_PRESETS = [
  {
    id: 'liuxiang',
    title: '刘翔体制编制二选一争议',
    titleEn: 'Liu Xiang Institutional Affiliation Dispute',
    category: 'Public Record',
    categoryZh: '公共事实',
    claim: '刘翔的公职编制最终是在华东师范大学，还是在上海市体育局？是否存在编制二选一冲突？',
    claimEn: 'Was Liu Xiang’s official institutional appointment at East China Normal University or the Shanghai Sports Bureau?',
    corpus: [
      {
        title: '东方早报：刘翔编制争议调查',
        text: '日前有报道称刘翔在华东师范大学办理了留校任教手续，其公职编制已落实。然而上海市体育局相关负责人随后向媒体澄清，刘翔的人事关系与公职编制一直保留在上海市体育局竞技体育训练管理中心，从未变更至高校。\n\n华东师大宣传部回应称，刘翔被聘为兼职教授及名誉教研员，并不占用大学的事业编制，其工资关系与干部编制仍由体育局统辖。外界所谓“二选一”属于对双聘性质的误读。',
        credibility: 0.95
      },
      {
        title: '新华社：上海市体育局关于运动员人事编制的声明',
        text: '新华社上海电：上海市体育局人事处正式发布通告，奥运冠军刘翔人事关系隶属于上海体育局。体育局与高校开展体教融合合作，刘翔受聘兼任高校导师，不改变其体制内人事关系。\n\n有关部门强调，现行人事纪律严格遵循一人一岗一编原则，刘翔不存在双重体制编制的情况。'
      }
    ]
  },
  {
    id: 'cambodia-thai',
    title: '柬泰柏威夏寺冲突率先开火责任',
    titleEn: 'Preah Vihear Border Dispute & First-Strike Claim',
    category: 'Geopolitics',
    categoryZh: '地缘冲突',
    claim: '柏威夏寺边境交火中，柬埔寨与泰国军方究竟哪一方率先越界并打响第一枪？',
    claimEn: 'In the Preah Vihear border skirmish, which side initiated fire and crossed the demarcated line first?',
    corpus: [
      {
        title: '联合国安理会中立观察团简报',
        text: '2011年2月4日下午，柬泰有争议边境区域发生交火。泰国方面声称柬军巡逻队越过实控线并向泰方哨所射击；柬埔寨国防部则坚决指责泰军首先炮击柬方实控阵地。\n\n由于双方阵地相距不足百米，且缺乏第三方全天候雷达监控，独立观察团无法单方面证实任何一方先开火的断言，现场证据显示双方在数分钟内几乎同时爆发接触战。',
        credibility: 0.92
      },
      {
        title: '路透社：东盟轮值主席国调停声明',
        text: '印尼外长在雅加达主持紧急会谈后表示，两国均提供了各自军方的巡逻日志与弹道记录，但叙事完全对立。东盟督察组认为，边境未勘定地带的巡逻摩擦导致双方误判，难以定性单方侵略责任。'
      }
    ]
  },
  {
    id: 'fin-audit',
    title: '某科技公司财报研发费用资本化质疑',
    titleEn: 'Tech Corp R&D Capitalization & Double-Counting Audit',
    category: 'Financial Due Diligence',
    categoryZh: '财务尽调',
    claim: '该上市公司2023年年报是否存在将日常运维支出违规资本化、并在不同子公司重复列支同一笔研发费用的情况？',
    claimEn: 'Did the publicly listed company improperly capitalize routine OPEX and double-count R&D expenses across subsidiaries?',
    corpus: [
      {
        title: '知名做空机构质疑报告',
        text: '报告指出，该公司2023年研发费用资本化率高达42%，显著高于同业均值15%。对比其子公司A与子公司B的专利申报记录与研发投入，发现两家公司就“高精度推理引擎”申报了金额完全一致的2.3亿元研发支出。\n\n做空机构据此指控其存在虚增资产与重复计提费用的重大造假行为。',
        credibility: 0.75
      },
      {
        title: '普华永道独立审计专项核查报告',
        text: '经专项穿透审计，子公司A与子公司B系就该研发项目签署了联合开发协议，各自承担50%成本（各1.15亿元），合并报表已按会计准则抵消内部交易，不存在重复列支。\n\n关于42%资本化率，项目已于2023年三季度通过客户验收并取得商用订单，符合无形资产开发阶段确认条件。会计师事务所出具了标准无保留意见。',
        credibility: 0.98
      }
    ]
  }
];
