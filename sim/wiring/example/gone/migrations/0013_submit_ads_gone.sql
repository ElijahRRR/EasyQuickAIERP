-- 登记表是谁的，那一行就由谁的迁移动。账本里交过，所以只停用，不删
update submit.actions set stopped = true where action = 'ad_bid';
